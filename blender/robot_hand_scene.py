"""Virtual robot hand for Blender (Phase 2).

Builds a hand shaped like the robot: a palm, four fingers of three segments
each, and a thumb that can bend and swing across the palm. Each finger has one
movement, like the robot's one servo per finger. The script then listens for
the finger values that tracking/hand_tracker.py sends and moves the hand live.

Run from the project folder (opens Blender with the hand ready):
    & "C:\\Program Files\\Blender Foundation\\Blender 5.3\\blender.exe" --python blender\\robot_hand_scene.py

Layout: the hand stands upright with fingers pointing up (+Z) and the palm
facing the camera (-Y). It is a right hand, so it looks like the mirror image
the tracker window shows when you hold up your right hand.
"""

from __future__ import annotations

import json
import math
import socket
import time

import bmesh
import bpy
from mathutils import Matrix, Vector

PORT = 5005
POLL_SECONDS = 1 / 60
NO_MESSAGE_TIMEOUT = 1.0  # seconds without a message before showing "waiting"

PALM_NORMAL = Vector((0, -1, 0))  # the palm faces the camera
PALM_WIDTH, PALM_HEIGHT, PALM_THICK = 0.085, 0.09, 0.024
FINGER_WIDTH, FINGER_THICK = 0.0165, 0.016

# x position of each finger's knuckle, and its three segment lengths (metres).
FINGERS = {
    "index": (-0.0285, (0.040, 0.025, 0.020)),
    "middle": (-0.0095, (0.045, 0.028, 0.022)),
    "ring": (0.0095, (0.042, 0.026, 0.021)),
    "pinky": (0.0285, (0.032, 0.020, 0.018)),
}
# How far each joint bends when the finger value is 1 (fully closed), degrees.
# The robot's linkage bends all three joints together, so one value drives all three.
FINGER_BEND = (80.0, 95.0, 65.0)

THUMB_ROOT = Vector((-0.036, -0.004, 0.018))
THUMB_DIRECTION = Vector((-0.55, -0.25, 0.80)).normalized()
THUMB_LENGTHS = (0.034, 0.030, 0.024)
THUMB_BEND = (40.0, 60.0)   # thumb bend joints at value 1, degrees
THUMB_SWING = 65.0          # thumb swing across the palm at value 1, degrees

STATE_KEY = "robot_hand_live_link"


# --- Building ------------------------------------------------------------------

def _material(name: str, rgb: tuple, metallic: float = 0.0, roughness: float = 0.5) -> bpy.types.Material:
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.diffuse_color = (*rgb, 1.0)  # colour in the Solid viewport
    mat.metallic, mat.roughness = metallic, roughness
    bsdf = mat.node_tree.nodes.get("Principled BSDF") if mat.node_tree else None
    if bsdf:  # colour in rendered views
        bsdf.inputs["Base Color"].default_value = (*rgb, 1.0)
        bsdf.inputs["Metallic"].default_value = metallic
        bsdf.inputs["Roughness"].default_value = roughness
    return mat


def _box(name: str, start: Vector, direction: Vector, length: float, width: float, thick: float,
         across: Vector, material, collection, bone: str | None, armature) -> bpy.types.Object:
    """A rounded block from `start` along `direction`, carried rigidly by `bone`.

    The block is pinned to its bone (bone parenting) rather than bent by it
    (armature deform). Moving a pinned block is just a new position for the
    graphics card; bending one rebuilds its shape every frame, which was too
    slow on Intel graphics (about 16 updates a second instead of 30+).
    """
    direction = direction.normalized()
    across = across.normalized()
    depth_axis = direction.cross(across).normalized()
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        x, y, z = v.co
        v.co = (start + direction * ((z + 0.5) * length) + across * (x * width) + depth_axis * (y * thick))
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    obj.data.materials.append(material)
    bevel = obj.modifiers.new("Rounded", "BEVEL")
    bevel.width, bevel.segments = min(width, thick, length) * 0.18, 3
    obj.parent = armature
    if bone:
        # Blender attaches a bone's children at the bone's tail; cancel that offset
        # (at rest pose) so the block stays exactly where it was built.
        pb = armature.pose.bones[bone]
        attach = armature.matrix_world @ pb.matrix @ Matrix.Translation((0, pb.bone.length, 0))
        obj.parent_type, obj.parent_bone = "BONE", bone
        obj.matrix_parent_inverse = attach.inverted()
    for poly in mesh.polygons:
        poly.use_smooth = False
    return obj


def build() -> bpy.types.Object:
    """Clear the scene and build the hand, camera and lights. Returns the armature."""
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    scene = bpy.context.scene
    collection = scene.collection

    arm_data = bpy.data.armatures.new("RobotHandRig")
    arm = bpy.data.objects.new("RobotHandRig", arm_data)
    collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm_data.edit_bones

    palm = eb.new("palm")
    palm.head, palm.tail = Vector((0, 0, 0)), Vector((0, 0, PALM_HEIGHT))
    palm.align_roll(PALM_NORMAL)

    for name, (x, lengths) in FINGERS.items():
        parent, z = palm, PALM_HEIGHT
        for i, length in enumerate(lengths, start=1):
            b = eb.new(f"{name}_{i}")
            b.head, b.tail = Vector((x, 0, z)), Vector((x, 0, z + length))
            b.align_roll(PALM_NORMAL)  # so bending turns the finger towards the palm side
            b.parent, b.use_connect = parent, i > 1
            parent, z = b, z + length

    # Thumb: a short upright pivot bone does the swing, then three bending bones.
    swing = eb.new("thumb_swing")
    swing.head, swing.tail = THUMB_ROOT, THUMB_ROOT + Vector((0, 0, 0.012))
    swing.align_roll(PALM_NORMAL)
    swing.parent = palm
    # The thumb bends towards the middle of the palm, in front of it.
    toward_palm = (Vector((1, 0, 0)) + PALM_NORMAL * 0.6)
    toward_palm = (toward_palm - THUMB_DIRECTION * toward_palm.dot(THUMB_DIRECTION)).normalized()
    parent, point = swing, THUMB_ROOT
    for i, length in enumerate(THUMB_LENGTHS, start=1):
        b = eb.new(f"thumb_{i}")
        b.head, b.tail = point, point + THUMB_DIRECTION * length
        b.align_roll(toward_palm)
        b.parent, b.use_connect = parent, False
        parent, point = b, point + THUMB_DIRECTION * length
    bpy.ops.object.mode_set(mode="OBJECT")
    arm.show_in_front = True
    arm.hide_viewport = True  # bones are hidden; the hand pieces show the pose

    for pb in arm.pose.bones:
        pb.rotation_mode = "XYZ"
    bpy.context.view_layer.update()  # pose bone positions are needed to pin the blocks

    shell = _material("RobotShell", (0.035, 0.035, 0.04), roughness=0.35)
    plate = _material("RobotPlate", (0.10, 0.10, 0.11), roughness=0.5)
    metal = _material("RobotMetal", (0.75, 0.75, 0.78), metallic=1.0, roughness=0.25)

    x_axis = Vector((1, 0, 0))
    _box("Palm", Vector((0, 0, 0)), Vector((0, 0, 1)), PALM_HEIGHT, PALM_WIDTH, PALM_THICK,
         x_axis, plate, collection, "palm", arm)
    _box("Wrist", Vector((0, 0.002, -0.05)), Vector((0, 0, 1)), 0.05, 0.06, 0.03,
         x_axis, metal, collection, "palm", arm)
    for name, (x, lengths) in FINGERS.items():
        z = PALM_HEIGHT
        for i, length in enumerate(lengths, start=1):
            gap = 0.0006  # thin gap between segments so the joints read clearly
            _box(f"{name}_{i}", Vector((x, 0, z + gap)), Vector((0, 0, 1)), length - 2 * gap,
                 FINGER_WIDTH * (1 - 0.06 * i), FINGER_THICK * (1 - 0.06 * i),
                 x_axis, shell if i != 1 else metal, collection, f"{name}_{i}", arm)
            z += length
    thumb_across = THUMB_DIRECTION.cross(PALM_NORMAL).normalized()
    point = THUMB_ROOT
    for i, length in enumerate(THUMB_LENGTHS, start=1):
        _box(f"thumb_{i}", point + THUMB_DIRECTION * 0.0006, THUMB_DIRECTION, length - 0.0012,
             0.019 * (1 - 0.05 * i), 0.017 * (1 - 0.05 * i), thumb_across,
             shell if i != 1 else metal, collection, f"thumb_{i}", arm)
        point = point + THUMB_DIRECTION * length

    # Status text under the hand.
    font = bpy.data.curves.new("HandStatus", type="FONT")
    font.body, font.size, font.align_x = "Waiting for the tracker", 0.012, "CENTER"
    status = bpy.data.objects.new("HandStatus", font)
    status.location, status.rotation_euler = (0, -0.03, -0.075), (math.radians(90), 0, 0)
    status.data.materials.append(_material("StatusText", (0.9, 0.9, 0.9)))
    collection.objects.link(status)

    cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    cam.location, cam.rotation_euler = (0, -0.6, 0.065), (math.radians(90), 0, 0)
    collection.objects.link(cam)
    scene.camera = cam
    for name, loc, energy in (("KeyLight", (-0.3, -0.4, 0.4), 4.0), ("FillLight", (0.4, -0.3, 0.1), 1.5)):
        light = bpy.data.objects.new(name, bpy.data.lights.new(name, "SUN"))
        light.location = loc
        light.rotation_euler = (Vector((0, 0, 0.07)) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        light.data.energy = energy
        collection.objects.link(light)
    if scene.world is None:
        scene.world = bpy.data.worlds.new("World")
    scene.world.color = (0.08, 0.11, 0.16)

    set_values(arm, {})
    return arm


# --- Posing ---------------------------------------------------------------------

def set_values(arm: bpy.types.Object, values: dict) -> None:
    """Pose the hand from finger values (0 open .. 1 closed). Missing values count as 0."""
    pose = arm.pose.bones
    for name in FINGERS:
        v = float(values.get(name, 0.0))
        for i, bend in enumerate(FINGER_BEND, start=1):
            pose[f"{name}_{i}"].rotation_euler = (math.radians(bend * v), 0, 0)
    curl = float(values.get("thumb_curl", 0.0))
    pose["thumb_1"].rotation_euler = (0, 0, 0)
    pose["thumb_2"].rotation_euler = (math.radians(THUMB_BEND[0] * curl), 0, 0)
    pose["thumb_3"].rotation_euler = (math.radians(THUMB_BEND[1] * curl), 0, 0)
    swing = float(values.get("thumb_swing", 0.0))
    # Turning about the pivot's own length (upright) carries the thumb round in front of the palm.
    pose["thumb_swing"].rotation_euler = (0, math.radians(THUMB_SWING * swing), 0)


# --- Live link from the tracker --------------------------------------------------

def _set_status(text: str) -> None:
    status = bpy.data.objects.get("HandStatus")
    if status and status.data.body != text:
        status.data.body = text


def poll_once() -> float | None:
    """Read every waiting message, apply the newest. Called by a Blender timer."""
    state = bpy.app.driver_namespace.get(STATE_KEY)
    arm = bpy.data.objects.get("RobotHandRig")
    if state is None or arm is None:
        return None  # scene gone or link stopped: stop the timer
    state["polls"] = state.get("polls", 0) + 1
    newest = None
    while True:
        try:
            newest = state["sock"].recv(4096)
        except (BlockingIOError, socket.timeout):
            break
        except OSError:
            break
    now = time.monotonic()
    if newest is not None:
        state["last_message"] = now
        try:
            msg = json.loads(newest)
        except ValueError:
            msg = {}
        if msg.get("hand") and msg.get("values"):
            set_values(arm, msg["values"])
            _set_status("Tracking")
        else:
            _set_status("No hand in view (holding last pose)")
        state["applied"] = state.get("applied", 0) + 1
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()
    elif now - state.get("last_message", 0) > NO_MESSAGE_TIMEOUT:
        _set_status("Waiting for the tracker")
    return POLL_SECONDS


def start_live_link(port: int = PORT) -> None:
    stop_live_link()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", port))
    sock.setblocking(False)
    bpy.app.driver_namespace[STATE_KEY] = {"sock": sock, "last_message": 0.0, "applied": 0}
    bpy.app.timers.register(poll_once, first_interval=POLL_SECONDS)
    print(f"Robot hand: listening for the tracker on 127.0.0.1:{port}")


def stop_live_link() -> None:
    state = bpy.app.driver_namespace.pop(STATE_KEY, None)
    if state:
        state["sock"].close()
    if bpy.app.timers.is_registered(poll_once):
        bpy.app.timers.unregister(poll_once)


def _look_through_camera() -> None:
    wm = bpy.context.window_manager
    for window in wm.windows if wm else []:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                space = area.spaces.active
                space.region_3d.view_perspective = "CAMERA"
                space.shading.type = "SOLID"
                space.shading.light = "STUDIO"
                space.shading.color_type = "MATERIAL"
                # Editing overlays (outlines, grid) are not needed to watch the hand,
                # and drawing them costs frame rate on Intel graphics.
                space.overlay.show_overlays = False


if __name__ == "__main__":
    build()
    _look_through_camera()
    start_live_link()

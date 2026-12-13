"""Checks for the Blender hand. Runs inside Blender with no window:

    & "C:\\Program Files\\Blender Foundation\\Blender 5.3\\blender.exe" -b --factory-startup --python tests\\blender_check.py -- [folder for pose pictures]

Prints PASS/FAIL per check and exits with code 1 if any fail. If a folder is
given, it also renders a picture of each test pose there.
"""

import json
import socket
import sys
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "blender"))
import robot_hand_scene as hand  # noqa: E402

failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    if not ok:
        failures.append(name)


def tip(arm, bone):
    bpy.context.view_layer.update()
    return arm.matrix_world @ arm.pose.bones[bone].tail


def mesh_centre(name):
    bpy.context.view_layer.update()
    obj = bpy.data.objects[name].evaluated_get(bpy.context.evaluated_depsgraph_get())
    verts = obj.to_mesh().vertices
    c = sum((obj.matrix_world @ v.co for v in verts), start=hand.Vector()) / len(verts)
    obj.to_mesh_clear()
    return c


arm = hand.build()

# Open hand: fingers straight up.
rest_index = tip(arm, "index_3")
check("open index points straight up", abs(rest_index.y) < 1e-6 and rest_index.z > 0.17, f"{tuple(round(c, 3) for c in rest_index)}")
rest_thumb = tip(arm, "thumb_3")
rest_index_mesh = mesh_centre("index_3")

# Closing a finger bends it towards the camera (palm side, -y) and down. In a full
# curl the tip tucks back towards the palm, so check the first joint sticks out
# in front and the tip stays on the palm side.
def is_closed(finger):
    return tip(arm, f"{finger}_1").y < -0.03 and tip(arm, f"{finger}_3").y < 0


hand.set_values(arm, {"index": 1.0})
closed_index = tip(arm, "index_3")
check("closed index curls in front of the palm", is_closed("index"),
      f"knuckle y={tip(arm, 'index_1').y:.3f}, tip y={closed_index.y:.3f}")
check("closed index tip comes down", closed_index.z < rest_index.z - 0.06, f"z={closed_index.z:.3f}")
check("other fingers stay open when only index closes", abs(tip(arm, "middle_3").y) < 1e-6)
moved = mesh_centre("index_3") - rest_index_mesh
check("index mesh follows its bone", moved.y < -0.02 and moved.z < -0.05, f"moved {tuple(round(c, 3) for c in moved)}")

# Thumb swing carries the thumb in front of the palm, towards the little finger side (+x).
hand.set_values(arm, {"thumb_swing": 1.0})
swung = tip(arm, "thumb_3")
check("thumb swing moves thumb in front of palm", swung.y < rest_thumb.y - 0.02, f"y {rest_thumb.y:.3f} -> {swung.y:.3f}")
check("thumb swing moves thumb across the palm", swung.x > rest_thumb.x + 0.02, f"x {rest_thumb.x:.3f} -> {swung.x:.3f}")

# Thumb bend curls the thumb tip towards the palm's middle.
hand.set_values(arm, {"thumb_curl": 1.0})
curled = tip(arm, "thumb_3")
check("thumb bend moves tip towards the palm", curled.x > rest_thumb.x + 0.015, f"x {rest_thumb.x:.3f} -> {curled.x:.3f}")

# Full fist: thumb tip ends in front of the fingers, not inside the palm.
hand.set_values(arm, {n: 1.0 for n in ("thumb_curl", "thumb_swing", "index", "middle", "ring", "pinky")})
fist_thumb = tip(arm, "thumb_3")
check("fist thumb sits in front of the palm", fist_thumb.y < -hand.PALM_THICK / 2, f"y={fist_thumb.y:.3f}")

# Live link: a message sent the way the tracker sends it moves the hand.
hand.set_values(arm, {})
hand.start_live_link(port=5099)
sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
msg = {"t": 0, "hand": True, "values": {"thumb_curl": 0, "thumb_swing": 0, "index": 0, "middle": 1, "ring": 0, "pinky": 0}}
sender.sendto(json.dumps(msg).encode(), ("127.0.0.1", 5099))
import time  # noqa: E402
time.sleep(0.05)
hand.poll_once()
check("live link applies a tracker message", is_closed("middle") and abs(tip(arm, "index_3").y) < 1e-6)
check("status says Tracking", bpy.data.objects["HandStatus"].data.body == "Tracking")
sender.sendto(json.dumps({"t": 0, "hand": False, "values": None}).encode(), ("127.0.0.1", 5099))
time.sleep(0.05)
hand.poll_once()
check("hand lost keeps the last pose", is_closed("middle"))
check("status says no hand", bpy.data.objects["HandStatus"].data.body.startswith("No hand"))
hand.stop_live_link()

# Pictures of each pose, to look at.
args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
if args:
    out = Path(args[0])
    out.mkdir(parents=True, exist_ok=True)
    scene = bpy.context.scene
    try:
        scene.render.engine = "BLENDER_WORKBENCH"
        scene.display.shading.light = "STUDIO"
        scene.display.shading.color_type = "MATERIAL"
    except TypeError:
        pass
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = 640, 480, 100
    poses = {
        "open": {},
        "fist": {n: 1.0 for n in ("thumb_curl", "thumb_swing", "index", "middle", "ring", "pinky")},
        "point": {"thumb_curl": 0.8, "thumb_swing": 0.8, "middle": 1, "ring": 1, "pinky": 1},
        "peace": {"thumb_curl": 0.8, "thumb_swing": 0.9, "ring": 1, "pinky": 1},
        "thumbs_up": {"index": 1, "middle": 1, "ring": 1, "pinky": 1},
        "half": {n: 0.5 for n in ("thumb_curl", "thumb_swing", "index", "middle", "ring", "pinky")},
    }
    bpy.data.objects["HandStatus"].data.body = ""
    for name, values in poses.items():
        hand.set_values(arm, values)
        scene.render.filepath = str(out / f"{name}.png")
        bpy.ops.render.render(write_still=True)
    # One from the side, to see the curl direction.
    cam = scene.camera
    cam.location, cam.rotation_euler = (0.6, -0.25, 0.08), (1.5708, 0, 1.18)
    hand.set_values(arm, poses["half"])
    scene.render.filepath = str(out / "half_side.png")
    bpy.ops.render.render(write_still=True)
    print("pictures in", out)

print("RESULT:", "all checks passed" if not failures else f"{len(failures)} failed: {failures}")
sys.exit(1 if failures else 0)

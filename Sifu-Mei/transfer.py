"""Transfer weights on aligned meshes in rest pose. Writes a new blend file."""
import sys
from pathlib import Path
import bpy


def transfer(source, target, rig):
    if source == target or source.type != 'MESH' or target.type != 'MESH' or rig.type != 'ARMATURE':
        raise ValueError("Expected distinct source and target meshes plus an armature")
    if target.data.users > 1 or target.parent or target.modifiers:
        raise ValueError("Use an unparented single-user target with modifiers removed")
    names = {b.name for b in rig.data.bones if b.use_deform}
    if not names.intersection(source.vertex_groups.keys()):
        raise ValueError("No matching deform groups")
    rig.data.pose_position = 'REST'
    bpy.ops.object.select_all(action='DESELECT')
    target.select_set(True)
    bpy.context.view_layer.objects.active = target
    target.vertex_groups.clear()
    source.select_set(True)
    bpy.context.view_layer.objects.active = source
    result = bpy.ops.object.data_transfer(
        data_type='VGROUP_WEIGHTS', vert_mapping='POLYINTERP_NEAREST',
        layers_select_src='ALL', layers_select_dst='NAME', use_create=True)
    if 'FINISHED' not in result:
        raise RuntimeError("Weight transfer failed")
    for group in list(target.vertex_groups):
        if group.name not in names:
            target.vertex_groups.remove(group)
    source.select_set(False)
    bpy.context.view_layer.objects.active = target
    bpy.ops.object.vertex_group_limit_total(group_select_mode='ALL', limit=4)
    bpy.ops.object.vertex_group_normalize_all(lock_active=False)
    bad = sum(abs(sum(g.weight for g in v.groups) - 1) > 0.001 for v in target.data.vertices)
    if bad or not len(target.data.vertices):
        raise ValueError(f"Check target geometry and weights ({bad} invalid vertices)")
    target.modifiers.new("Sifu rig", 'ARMATURE').object = rig
    rig.data.pose_position = 'POSE'


if __name__ == "__main__":
    src, dst, arm, output = sys.argv[sys.argv.index("--") + 1:]
    path = Path(output).resolve()
    if path.exists() or path.suffix != ".blend":
        raise ValueError("Choose a new .blend output")
    transfer(*(bpy.data.objects[n] for n in (src, dst, arm)))
    bpy.ops.wm.save_as_mainfile(filepath=str(path))

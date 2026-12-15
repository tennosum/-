"""Export only the character and PSK armature. Use a fresh output path."""
import bpy, sys
from pathlib import Path
path = Path(sys.argv[sys.argv.index('--')+1]).resolve()
if path.exists() or path.suffix.lower()!='.fbx':
    raise ValueError('Choose a new .fbx path')
bpy.ops.object.select_all(action='DESELECT')
for name in ('Body','Outfit','Armature'):
    obj = bpy.data.objects[name]
    obj.hide_set(False)
    obj.select_set(True)
rig = bpy.data.objects['Armature']
rig.data.pose_position = 'REST'
bpy.context.view_layer.objects.active = rig
assert {o.name for o in bpy.context.selected_objects} == {'Body','Outfit','Armature'}
for obj in [bpy.data.objects['Body'],bpy.data.objects['Outfit']]:
    obj.parent = rig
    obj.matrix_parent_inverse = rig.matrix_world.inverted()
bpy.ops.export_scene.fbx(filepath=str(path),use_selection=True,object_types={'MESH','ARMATURE'},
    add_leaf_bones=False, use_armature_deform_only=False, bake_anim=False,
    apply_unit_scale=True,apply_scale_options='FBX_SCALE_UNITS',use_mesh_modifiers=False,
    axis_forward='-Y',axis_up='Z',path_mode='COPY',embed_textures=True)

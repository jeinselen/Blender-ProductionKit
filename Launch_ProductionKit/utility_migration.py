import bpy
from bpy.app.handlers import persistent

###########################################################################
# Legacy property migration
#
#	Properties were renamed to the productionkit_ prefix. Blender keeps the values of
#	unregistered properties as raw custom properties on the datablock, so they can be
#	copied across under the new name (preserving nested groups, collections, and enum
#	values exactly) and the old entries removed.
#
#	Values already set under the new name always win; nothing is overwritten.
#
#	Add-on preferences are migrated the same way, through the system property group of the
#	preferences (tested in Blender 5.2 and 5.3). Renamed fields keep the value the user chose.

# {old name: new name}
SCENE_RENAMES = {
	"production_kit_settings": "productionkit_settings",
	"palette_local": "productionkit_palette",
	"production_kit_image_formats": "productionkit_image_formats",
	"production_kit_image_formats_index": "productionkit_image_formats_index",
}

WORKSPACE_RENAMES = {
	"production_kit_follow_scene": "productionkit_follow_scene",
}

# Add-on preferences renamed by the naming convention pass (<feature>_<property>)
PREFERENCE_RENAMES = {
	"images_category_node": "image_category_node",
	"images_category_image": "image_category_image",
	"drivers_category_view3d": "driver_category_view3d",
	"keyframes_category_view3d": "vertex_location_category_view3d",
	"overlays_category_view3d": "timeline_category_view3d",
	"overlays_category_dopesheet": "timeline_category_dopesheet",
	"overlays_category_sequencer": "timeline_category_sequencer",
	"overlays_category_graph": "timeline_category_graph",
	"overlays_category_nla": "timeline_category_nla",
	"version_keepbackup": "version_keep_backup",
}



# Blender 5.0+ stores properties registered through bpy.props in a separate "system" group;
# earlier versions (and any custom properties) use the datablock itself. Old files may hold
# the values in either place, so both are searched and the result is written where the
# registered property will read it. Lookups never create the system group (that would mark
# the datablock as changed); it is only created when a value is actually written.
def _storages(block):
	system = block.bl_system_properties_get(do_create=False)
	return [storage for storage in (system, block) if storage is not None]



# Convert an ID property value into plain Python data that can be assigned back
def _plain(value):
	if hasattr(value, "keys") and hasattr(value, "items"):
		return {key: _plain(item) for key, item in value.items()}
	if hasattr(value, "to_list"):
		return value.to_list()
	if isinstance(value, (str, bytes)):
		return value
	try:
		return [_plain(item) for item in value]
	except TypeError:
		return value



# Reading a pointer or collection property can lazily create an empty value under the
# new name. Scalar properties do not do this, so a stored zero or false is explicit.
def _is_blank(value):
	if isinstance(value, dict):
		return all(_is_blank(item) for item in value.values())
	if isinstance(value, list):
		return len(value) == 0
	return not value



# Move raw properties from the old name to the new name on a single datablock
def _migrate_block(block, renames):
	storages = _storages(block)
	system = block.bl_system_properties_get(do_create=False)
	migrated = 0
	for old, new in renames.items():
		source = next((s for s in storages if old in s.keys()), None)
		if source is None:
			continue
		# A stored scalar always wins, including zero and false. Empty pointer/collection
		# values may have been created by an RNA read, so migrate over those.
		if system is not None and new in system.keys():
			prop = block.bl_rna.properties.get(new)
			if (prop is not None and prop.type not in {'POINTER', 'COLLECTION'}) or not _is_blank(_plain(system[new])):
				continue
		value = _plain(source[old])
		# Only now is there something to write, so create the system group if it doesn't exist yet
		if system is None:
			system = block.bl_system_properties_get(do_create=True)
		# Group values can't be assigned over an existing group
		if new in system.keys():
			del system[new]
		system[new] = value
		del source[old]
		migrated += 1
	return migrated



# Move renamed add-on preference values (user choices made before the rename)
def migrate_preferences():
	addon = bpy.context.preferences.addons.get(__package__)
	if addon is None:
		return 0
	system = addon.preferences.bl_system_properties_get(do_create=False)
	if system is None:
		return 0
	migrated = 0
	for old, new in PREFERENCE_RENAMES.items():
		if old not in system.keys():
			continue
		# A value already set under the new name wins
		if new not in system.keys():
			system[new] = system[old]
		del system[old]
		migrated += 1
	return migrated



def migrate_file_data():
	migrated = 0
	for scene in bpy.data.scenes:
		if scene.library is None:
			migrated += _migrate_block(scene, SCENE_RENAMES)
	workspaces = 0
	for workspace in bpy.data.workspaces:
		if workspace.library is None:
			workspaces += _migrate_block(workspace, WORKSPACE_RENAMES)
	# Resume scene following if a migrated workspace had it enabled
	if workspaces:
		from . import sequence_scene
		sequence_scene._on_load_post()
	return migrated + workspaces



@persistent
def _on_load_post(*args):
	migrate_file_data()



# Deferred so that bpy.data is available when the extension is enabled at startup
def _deferred():
	migrate_file_data()
	return None



###########################################################################
# Registration

def register():
	# Preferences are global, so they only need to be carried over once per session
	migrate_preferences()
	if _on_load_post not in bpy.app.handlers.load_post:
		bpy.app.handlers.load_post.append(_on_load_post)
	# Migrate the file that is already open
	bpy.app.timers.register(_deferred, first_interval=0.0)



def unregister():
	if _on_load_post in bpy.app.handlers.load_post:
		bpy.app.handlers.load_post.remove(_on_load_post)
	if bpy.app.timers.is_registered(_deferred):
		bpy.app.timers.unregister(_deferred)

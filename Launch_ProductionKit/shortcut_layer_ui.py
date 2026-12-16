import bpy
import json

from . import shortcut_layer as core

###########################################################################
# Shortcut Layer: operators, right-click menu and preferences UI
#
# The logic (file, model, apply, conflicts) is in shortcut_layer.py. See KEYMAP_LAYER.md for the design.

# Keys the capture ignores: pointer movement, timers, and modifier keys on their own
IGNORED_EVENTS = {
	'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE', 'TIMER', 'TIMER0', 'TIMER1', 'TIMER2', 'TIMER_JOB', 'TIMER_AUTOSAVE',
	'TIMER_REPORT', 'TIMER_REGION_TOOLTIP', 'WINDOW_DEACTIVATE', 'NONE', 'TEXTINPUT', 'EXIT',
	'LEFT_CTRL', 'RIGHT_CTRL', 'LEFT_SHIFT', 'RIGHT_SHIFT', 'LEFT_ALT', 'RIGHT_ALT', 'OSKEY', 'HYPER',
}

CAPTURE_HELP = "Press a key combination.   Esc: cancel   Backspace: clear"

MODIFIER_ITEMS = [
	('shift', "Shift", ""), ('ctrl', "Ctrl", ""), ('alt', "Alt", ""), ('oskey', "Cmd / Super / Win", ""), ('hyper', "Hyper", ""),
]


def sensitive_warning(event):
	"""Keys Blender relies on elsewhere: allowed, but worth a warning when capturing"""
	key = event.get("type")
	plain = not any(event.get(m) for m in core.MODIFIERS)
	if key in {'RET', 'NUMPAD_ENTER', 'ESC'} and plain:
		return "Confirm and cancel keys are used by modal operators, which take them first."
	if key == 'F3' and plain:
		return "F3 opens Blender's operator search."
	if key == 'Q' and event.get("ctrl") and not (event.get("alt") or event.get("shift") or event.get("oskey")):
		return "Ctrl Q quits Blender."
	return ""


def _fail(operator, error):
	operator.report({'ERROR'}, str(error))
	return {'CANCELLED'}


###########################################################################
# Capture: record the next key or mouse button

_extra_keymaps = set()
_keymap_cache = []


def _keymap_items(self, context):
	names = sorted(set(core.selectable_keymaps()) | _extra_keymaps)
	_keymap_cache[:] = [(name, name, "") for name in names]
	return _keymap_cache


def parse_event(text):
	return core.normalize_event(json.loads(text))


def open_confirm(context, **properties):
	"""Show the confirm popup (a separate function so tests can replace it; background Blender has no window)"""
	bpy.ops.productionkit.shortcut_layer_confirm('INVOKE_DEFAULT', **properties)


def start_capture(**properties):
	"""Start recording a key (a separate function so tests can replace it; background Blender has no window)"""
	bpy.ops.productionkit.shortcut_layer_assign('INVOKE_DEFAULT', **properties)


def _capture_area(window):
	"""An area to show the capture prompt in when the operator was started from a popup (which has no area)"""
	if window is None:
		return None
	areas = window.screen.areas
	return next((a for a in areas if a.type == 'PREFERENCES'), None) or (areas[0] if len(areas) else None)


class PRODUCTIONKIT_OT_shortcut_layer_assign(bpy.types.Operator):
	"""Record a key combination for this command and save it to the shortcut layer"""
	bl_idname = "productionkit.shortcut_layer_assign"
	bl_label = "Assign Layer Shortcut"
	bl_options = {'INTERNAL'}

	operator: bpy.props.StringProperty(name="Operator", description="Operator identifier, for example object.shade_smooth")
	props_json: bpy.props.StringProperty(name="Properties", description="Operator properties as JSON", default="{}")
	entry_id: bpy.props.StringProperty(name="Entry", description="Existing layer shortcut to change (empty for a new one)")
	keymap: bpy.props.StringProperty(name="Keymap", description="Keymap to put the shortcut in (empty to choose from the operator)")
	label: bpy.props.StringProperty(name="Label", description="Display name (empty to use the operator name)")

	def invoke(self, context, event):
		if not core.can_write():
			return _fail(self, core.state.error or "The shortcut layer can't be edited right now")
		if not self.operator:
			return _fail(self, "No command to assign a shortcut to")
		context.window_manager.modal_handler_add(self)
		# The Preferences window has no status bar, so the prompt is also shown in the area header and
		# the cursor changes, otherwise nothing tells the user a key is expected (and the next click would be recorded)
		self._window = context.window
		self._area = context.area or _capture_area(context.window)
		if context.workspace:
			context.workspace.status_text_set(CAPTURE_HELP)
		if self._area:
			self._area.header_text_set(CAPTURE_HELP)
		if self._window:
			self._window.cursor_modal_set('CROSSHAIR')
		return {'RUNNING_MODAL'}

	def _finish(self, context):
		if context.workspace:
			context.workspace.status_text_set(None)
		area, window = getattr(self, "_area", None), getattr(self, "_window", None)
		try:
			if area:
				area.header_text_set(None)
		except ReferenceError:
			pass
		try:
			if window:
				window.cursor_modal_restore()
		except ReferenceError:
			pass

	def modal(self, context, event):
		if event.type in IGNORED_EVENTS or event.value != 'PRESS':
			return {'RUNNING_MODAL'}
		self._finish(context)
		if event.type == 'ESC':
			return {'CANCELLED'}
		if event.type in {'LEFTMOUSE', 'RIGHTMOUSE'} and not any(getattr(event, m, False) for m in core.MODIFIERS):
			# A plain click is almost always a stray click, not a wanted shortcut (it would break the UI)
			self.report({'INFO'}, "Cancelled: a plain mouse click can't be a layer shortcut")
			return {'CANCELLED'}
		recorded = core.event_from_blender_event(event)
		if event.type == 'BACK_SPACE' and not any(recorded[m] for m in core.MODIFIERS):
			if not self.entry_id:
				return {'CANCELLED'}
			try:
				core.edit(lambda data: core.remove_entry_data(data, self.entry_id))
			except core.ShortcutError as error:
				return _fail(self, error)
			self.report({'INFO'}, "Layer shortcut removed")
			return {'FINISHED'}
		entry = core.find_entry(self.entry_id) if self.entry_id else None
		# A keymap passed in (the confirm dialog's current choice, when recording again) wins over the entry's own
		if self.keymap:
			spec = core.keymap_spec(self.keymap)
		elif entry:
			spec = (entry["keymap"]["name"], entry["keymap"]["space_type"], entry["keymap"]["region_type"])
		else:
			spec = core.guess_keymap(self.operator, context)
		_extra_keymaps.add(spec[0])
		open_confirm(context, operator=self.operator, props_json=self.props_json, entry_id=self.entry_id,
			label=self.label, keymap=spec[0], event=json.dumps(recorded))
		return {'FINISHED'}

	def cancel(self, context):
		self._finish(context)


class PRODUCTIONKIT_OT_shortcut_layer_confirm(bpy.types.Operator):
	"""Check the recorded shortcut for conflicts, choose its keymap, and save it to the shortcut layer"""
	bl_idname = "productionkit.shortcut_layer_confirm"
	bl_label = "Save Layer Shortcut"
	bl_options = {'INTERNAL'}

	operator: bpy.props.StringProperty()
	props_json: bpy.props.StringProperty(default="{}")
	entry_id: bpy.props.StringProperty()
	label: bpy.props.StringProperty()
	event: bpy.props.StringProperty(description="Recorded event as JSON")
	keymap: bpy.props.EnumProperty(name="Keymap", description="Keymap the shortcut works in", items=_keymap_items)
	record_again: bpy.props.BoolProperty(name="Record Again", options={'SKIP_SAVE'},
		description="Don't save this key: press Save Shortcut, then press the new key combination")

	def invoke(self, context, event):
		return context.window_manager.invoke_props_dialog(self, width=420, confirm_text="Save Shortcut")

	def draw(self, context):
		layout = self.layout
		event = parse_event(self.event)
		try:
			properties = json.loads(self.props_json or "{}")
		except ValueError:
			properties = {}
		label = self.label or core.command_label(self.operator, properties)
		layout.label(text=label)
		layout.label(text=core.event_text(event), icon='KEY_HLT')
		layout.prop(self, "keymap")
		layout.prop(self, "record_again", text="Record a Different Key Instead", icon='REC', toggle=True)
		if self.record_again:
			layout.label(text="Press Save Shortcut, then press the new key combination", icon='INFO')
			return
		for _kind, text in core.preview_conflicts(core.keymap_spec(self.keymap), event, self.entry_id or None):
			layout.label(text=text, icon='ERROR')
		warning = sensitive_warning(event)
		if warning:
			layout.label(text=warning, icon='INFO')

	def execute(self, context):
		if self.record_again:
			start_capture(operator=self.operator, props_json=self.props_json, entry_id=self.entry_id, label=self.label, keymap=self.keymap)
			return {'FINISHED'}
		try:
			event = parse_event(self.event)
			properties = json.loads(self.props_json or "{}")
			spec = core.keymap_spec(self.keymap)
		except (ValueError, TypeError) as error:
			return _fail(self, f"Could not read the recorded shortcut: {error}")

		def change(data):
			if self.entry_id:
				entry = next((e for i, e in enumerate(data["entries"]) if core.entry_key(e, i) == self.entry_id), None)
				if entry is None:
					raise core.ShortcutError("That shortcut no longer exists")
				entry["keymap"] = {"name": spec[0], "space_type": spec[1], "region_type": spec[2]}
				core.set_entry_event(entry, event)
				return
			entry = core.make_entry(spec, self.operator, properties, event, self.label)
			problem = core.validate_entry(entry)
			if problem:
				raise core.ShortcutError(problem)
			data["entries"].append(entry)

		try:
			core.edit(change)
		except core.ShortcutError as error:
			return _fail(self, error)
		self.report({'INFO'}, "Layer shortcut saved: " + core.event_text(event))
		return {'FINISHED'}


###########################################################################
# Small entry actions

class PRODUCTIONKIT_OT_shortcut_layer_remove(bpy.types.Operator):
	"""Remove this shortcut from the layer file"""
	bl_idname = "productionkit.shortcut_layer_remove"
	bl_label = "Remove Layer Shortcut"
	bl_options = {'INTERNAL'}

	entry_id: bpy.props.StringProperty()

	def execute(self, context):
		try:
			removed = core.edit(lambda data: core.remove_entry_data(data, self.entry_id))
		except core.ShortcutError as error:
			return _fail(self, error)
		if not removed:
			return _fail(self, "That shortcut no longer exists")
		self.report({'INFO'}, "Layer shortcut removed")
		return {'FINISHED'}


class PRODUCTIONKIT_OT_shortcut_layer_toggle(bpy.types.Operator):
	"""Switch a layer shortcut on or off (or the whole layer, when no shortcut is given)"""
	bl_idname = "productionkit.shortcut_layer_toggle"
	bl_label = "Toggle Layer Shortcut"
	bl_options = {'INTERNAL'}

	entry_id: bpy.props.StringProperty(description="Shortcut to switch (empty for the whole layer)")

	@classmethod
	def description(cls, context, properties):
		return "Switch this shortcut on or off" if properties.entry_id else "Switch the whole shortcut layer on or off. Saved in the shortcut file"

	def execute(self, context):
		def change(data):
			if not self.entry_id:
				data["enabled"] = not data.get("enabled", True)
				return
			entry = next((e for i, e in enumerate(data["entries"]) if core.entry_key(e, i) == self.entry_id), None)
			if entry is None or not isinstance(entry, dict):
				raise core.ShortcutError("That shortcut no longer exists")
			entry["enabled"] = not entry.get("enabled", True)
			entry["modified"] = core._now()

		try:
			core.edit(change)
		except core.ShortcutError as error:
			return _fail(self, error)
		return {'FINISHED'}


class PRODUCTIONKIT_OT_shortcut_layer_info(bpy.types.Operator):
	"""Conflicts and problems for this shortcut (the hover text is the details)"""
	bl_idname = "productionkit.shortcut_layer_info"
	bl_label = "Shortcut Details"
	bl_options = {'INTERNAL'}

	entry_id: bpy.props.StringProperty()

	@classmethod
	def description(cls, context, properties):
		return core.entry_info(properties.entry_id) or "No problems"

	def execute(self, context):
		return {'FINISHED'}


class PRODUCTIONKIT_OT_shortcut_layer_toggle_group(bpy.types.Operator):
	"""Show or hide the shortcuts of this keymap"""
	bl_idname = "productionkit.shortcut_layer_toggle_group"
	bl_label = "Toggle Keymap Group"
	bl_options = {'INTERNAL'}

	group: bpy.props.StringProperty()

	def execute(self, context):
		ui = context.window_manager.productionkit_shortcut_layer
		hidden = [name for name in ui.collapsed.split("\n") if name]
		if self.group in hidden:
			hidden.remove(self.group)
		else:
			hidden.append(self.group)
		ui.collapsed = "\n".join(hidden)
		return {'FINISHED'}


class PRODUCTIONKIT_OT_shortcut_layer_reload(bpy.types.Operator):
	"""Read the shortcut file again and reapply the layer"""
	bl_idname = "productionkit.shortcut_layer_reload"
	bl_label = "Reload Shortcut Layer"
	bl_options = {'INTERNAL'}

	def execute(self, context):
		core.load()
		core.apply()
		core.refresh_conflicts()
		if core.state.mode != core.MODE_OK:
			self.report({'WARNING'}, core.state.error)
		else:
			self.report({'INFO'}, "Shortcut layer reloaded")
		return {'FINISHED'}


class PRODUCTIONKIT_OT_shortcut_layer_backup(bpy.types.Operator):
	"""Copy the shortcut file into the backups folder now"""
	bl_idname = "productionkit.shortcut_layer_backup"
	bl_label = "Back Up Shortcuts Now"
	bl_options = {'INTERNAL'}

	def execute(self, context):
		try:
			target = core.backup_current()
		except core.ShortcutError as error:
			return _fail(self, error)
		self.report({'INFO'}, "Backed up to " + target if target else "Nothing to back up: no file, or the newest backup is identical")
		return {'FINISHED'}


class PRODUCTIONKIT_OT_shortcut_layer_export(bpy.types.Operator):
	"""Save a copy of the shortcut layer to a file"""
	bl_idname = "productionkit.shortcut_layer_export"
	bl_label = "Export Shortcut Layer"
	bl_options = {'INTERNAL'}

	filepath: bpy.props.StringProperty(subtype='FILE_PATH')
	filename_ext = ".json"
	filter_glob: bpy.props.StringProperty(default="*.json", options={'HIDDEN'})

	def invoke(self, context, event):
		self.filepath = "productionkit_shortcuts.json"
		context.window_manager.fileselect_add(self)
		return {'RUNNING_MODAL'}

	def execute(self, context):
		if core.state.mode != core.MODE_OK:
			return _fail(self, core.state.error or "The shortcut layer can't be exported right now")
		try:
			with open(bpy.path.abspath(self.filepath), "w", encoding="utf-8") as handle:
				handle.write(core.serialize(core.state.data))
		except OSError as error:
			return _fail(self, f"Could not write the export: {error}")
		self.report({'INFO'}, "Exported " + self.filepath)
		return {'FINISHED'}


###########################################################################
# Recovery dialog for a shortcut file that can't be read

_backup_cache = []


def _backup_items(self, context):
	_backup_cache[:] = [(b["path"], b["label"], b["name"]) for b in core.list_backups()] or [("NONE", "No backups found", "")]
	return _backup_cache


class PRODUCTIONKIT_OT_shortcut_layer_recovery(bpy.types.Operator):
	"""Restore a shortcut file backup, or carry on without custom shortcuts this session"""
	bl_idname = "productionkit.shortcut_layer_recovery"
	bl_label = "Production Kit: Shortcut File"
	bl_options = {'INTERNAL'}

	action: bpy.props.EnumProperty(name="Action", items=[
		('RESTORE', "Restore a backup", "Replace the shortcut file with a backup. A damaged file is renamed, never deleted"),
		('CONTINUE', "Continue without custom shortcuts this session", "Apply nothing and leave the file untouched. Asked again at the next startup"),
	], default='CONTINUE')
	backup: bpy.props.EnumProperty(name="Backup", items=_backup_items)
	restore_only: bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})

	def invoke(self, context, event):
		if core.list_backups():
			self.action = 'RESTORE'
		return context.window_manager.invoke_props_dialog(self, width=520, confirm_text="OK")

	def draw(self, context):
		layout = self.layout
		damaged = core.state.mode == core.MODE_CORRUPT
		layout.label(text="The shortcut file can't be read" if damaged else "Restore a shortcut file backup", icon='ERROR' if damaged else 'RECOVER_LAST')
		layout.label(text=core.file_path())
		if damaged:
			layout.label(text=core.state.error)
		column = layout.column()
		if self.restore_only:
			column.prop(self, "backup")
		else:
			column.prop(self, "action", expand=True)
			row = column.row()
			row.enabled = self.action == 'RESTORE'
			row.prop(self, "backup")
		layout.operator("wm.path_open", text="Open Folder", icon='FILE_FOLDER').filepath = core.directory()

	def execute(self, context):
		if self.action == 'CONTINUE' and not self.restore_only:
			core.skip_this_session()
			self.report({'INFO'}, "Continuing without custom shortcuts this session")
			return {'FINISHED'}
		if self.backup in ("", "NONE"):
			return _fail(self, "There is no backup to restore")
		try:
			moved = core.restore_backup(self.backup)
		except core.ShortcutError as error:
			return _fail(self, error)
		self.report({'INFO'}, "Backup restored" + (f". The damaged file was kept as {moved}" if moved else ""))
		return {'FINISHED'}


###########################################################################
# Platform rules

RULE_PRESETS = {'SAME': core.RULE_IDENTITY, 'SWAP': core.RULE_SWAP_CTRL_CMD}


def describe_rule(rule):
	if rule is None:
		return "No rule"
	if rule == core.RULE_IDENTITY:
		return "Same keys"
	if rule == core.RULE_SWAP_CTRL_CMD:
		return "Swap Ctrl and Cmd"
	return "Custom"


class PRODUCTIONKIT_OT_shortcut_layer_rule_preset(bpy.types.Operator):
	"""Set how modifier keys translate between two systems"""
	bl_idname = "productionkit.shortcut_layer_rule_preset"
	bl_label = "Set Platform Rule"
	bl_options = {'INTERNAL'}

	source: bpy.props.StringProperty(description="Platform the shortcuts were recorded on")
	target: bpy.props.StringProperty(description="Platform they are applied on")
	preset: bpy.props.EnumProperty(items=[('SAME', "Same keys", "Blender receives the same modifiers on both systems"),
		('SWAP', "Swap Ctrl and Cmd", "Ctrl on one system plays Cmd's role on the other")])

	def execute(self, context):
		try:
			core.edit(lambda data: core.set_rule(data, self.source, self.target, RULE_PRESETS[self.preset]))
		except (core.ShortcutError, ValueError) as error:
			return _fail(self, error)
		return {'FINISHED'}


class PRODUCTIONKIT_OT_shortcut_layer_rule(bpy.types.Operator):
	"""Edit how each modifier key translates between two systems"""
	bl_idname = "productionkit.shortcut_layer_rule"
	bl_label = "Platform Rule"
	bl_options = {'INTERNAL'}

	source: bpy.props.StringProperty()
	target: bpy.props.StringProperty()
	shift: bpy.props.EnumProperty(name="Shift", items=MODIFIER_ITEMS, default='shift')
	ctrl: bpy.props.EnumProperty(name="Ctrl", items=MODIFIER_ITEMS, default='ctrl')
	alt: bpy.props.EnumProperty(name="Alt", items=MODIFIER_ITEMS, default='alt')
	oskey: bpy.props.EnumProperty(name="Cmd / Super / Win", items=MODIFIER_ITEMS, default='oskey')
	hyper: bpy.props.EnumProperty(name="Hyper", items=MODIFIER_ITEMS, default='hyper')

	def invoke(self, context, event):
		rule = core.get_rule(core.state.data, self.source, self.target) or core.RULE_IDENTITY
		for modifier in core.MODIFIERS:
			setattr(self, modifier, rule[modifier])
		return context.window_manager.invoke_props_dialog(self, width=360, confirm_text="Save Rule")

	def draw(self, context):
		layout = self.layout
		layout.label(text="{} → {}: each modifier becomes".format(core.platform_name(self.source), core.platform_name(self.target)))
		for modifier in core.MODIFIERS:
			layout.prop(self, modifier)

	def execute(self, context):
		rule = {modifier: getattr(self, modifier) for modifier in core.MODIFIERS}
		if not core.rule_is_valid(rule):
			return _fail(self, "Two modifiers can't become the same one: each must map to a different modifier")
		try:
			core.edit(lambda data: core.set_rule(data, self.source, self.target, rule))
		except (core.ShortcutError, ValueError) as error:
			return _fail(self, error)
		return {'FINISHED'}


###########################################################################
# Add a shortcut for a command, menu, pie menu, panel or asset shelf from a search (things with no button to right-click)

_operator_cache = []
_ui_cache = []
_search_cache = {}


def _operators():
	if not _operator_cache:
		found = []
		for module in dir(bpy.ops):
			if module.startswith("_"):
				continue
			for name in dir(getattr(bpy.ops, module)):
				idname = f"{module}.{name}"
				if idname.startswith("productionkit.shortcut_layer"):
					continue
				rna = core.operator_rna(idname)
				if rna is not None:
					found.append((idname, rna.name or idname, idname))
		_operator_cache.extend(found)
	return _operator_cache


def _ui_items():
	"""Search items for menus, pie menus, panels and asset shelves: ('MENU:VIEW3D_MT_view', 'Menu: View (VIEW3D_MT_view)', ...)"""
	if not _ui_cache:
		for kind, idname, label, _space in core.ui_types():
			if idname.startswith("PRODUCTIONKIT_MT_shortcut_layer"):
				continue
			noun = core.UI_COMMANDS[kind][1]
			_ui_cache.append((f"{kind}:{idname}", f"{noun}: {label} ({idname})", f"{core.UI_COMMANDS[kind][0]} {idname}"))
	return _ui_cache


def _command_items(self, context):
	"""Every operator plus every menu and panel. From the right-click menu (ui_only): menus and panels only, the current
	editor's first. Blender keeps only the strings of the list returned last, so each list is cached."""
	ui_only = bool(getattr(self, "ui_only", False))
	space = getattr(getattr(context, "space_data", None), "type", None) if ui_only else None
	key = (ui_only, space)
	if key not in _search_cache:
		if ui_only:
			prefixes = tuple(prefix for prefix, kind in core.UI_PREFIX_SPACES.items() if kind == space)
			_search_cache[key] = sorted(_ui_items(), key=lambda item: (not item[0].partition(":")[2].startswith(prefixes or ("\0",)), item[1].lower()))
		else:
			_search_cache[key] = sorted(_operators() + _ui_items(), key=lambda item: item[1].lower())
	return _search_cache[key]


def resolve_command(command, context=None):
	"""Search item identifier → (operator, properties, keymap spec)"""
	kind, separator, idname = command.partition(":")
	if separator and kind in core.UI_COMMANDS:
		cls = getattr(bpy.types, idname, None)
		operator, properties = core.ui_command(kind, idname)
		return operator, properties, core.guess_ui_keymap(idname, getattr(cls, "bl_space_type", None))
	return command, {}, core.guess_keymap(command, context)


class PRODUCTIONKIT_OT_shortcut_layer_add(bpy.types.Operator):
	"""Search for a command, menu, pie menu, panel or asset shelf and add it to the list, then click its key field and press the shortcut"""
	bl_idname = "productionkit.shortcut_layer_add"
	bl_label = "Add Layer Shortcut"
	bl_property = "command"
	bl_options = {'INTERNAL'}

	command: bpy.props.EnumProperty(name="Command", items=_command_items)
	ui_only: bpy.props.BoolProperty(options={'HIDDEN', 'SKIP_SAVE'},
		description="Search menus and panels only, then record the key right away (used from the right-click menu)")

	@classmethod
	def description(cls, context, properties):
		if properties.ui_only:
			return "Search for the menu, pie menu, panel or asset shelf this button opens, then press the shortcut"
		return cls.__doc__

	def invoke(self, context, event):
		if not core.can_write():
			return _fail(self, core.state.error or "The shortcut layer can't be edited right now")
		context.window_manager.invoke_search_popup(self)
		return {'RUNNING_MODAL'}

	def execute(self, context):
		if not self.command:
			return {'CANCELLED'}
		operator, properties, keymap = resolve_command(self.command, context)
		if getattr(self, "ui_only", False):
			start_capture(operator=operator, props_json=json.dumps(properties), entry_id="", label="", keymap=keymap[0])
			return {'FINISHED'}
		# Like Add New in Preferences > Keymap: the item starts without a key, open and highlighted, and the key is typed
		# into its key field in the list
		entry = core.make_entry(keymap, operator, properties, {"type": "NONE", "value": "PRESS"})
		core.state.expand.add(entry["id"])
		try:
			core.edit(lambda data: data["entries"].append(entry))
		except core.ShortcutError as error:
			core.state.expand.discard(entry["id"])
			return _fail(self, error)
		ui = bpy.context.window_manager.productionkit_shortcut_layer
		ui.collapsed = "\n".join(name for name in ui.collapsed.split("\n") if name and name != entry["keymap"]["name"])
		self.report({'INFO'}, "Added {}: click its key field and press the shortcut".format(entry["label"]))
		return {'FINISHED'}


class PRODUCTIONKIT_OT_shortcut_layer_keymap(bpy.types.Operator):
	"""Move this shortcut to another keymap, which decides where it works (3D View, Node Editor, Window...)"""
	bl_idname = "productionkit.shortcut_layer_keymap"
	bl_label = "Change Keymap"
	bl_options = {'INTERNAL'}

	entry_id: bpy.props.StringProperty()
	keymap: bpy.props.EnumProperty(name="Keymap", description="Keymap the shortcut works in", items=_keymap_items)

	def invoke(self, context, event):
		entry = core.find_entry(self.entry_id) if core.can_write() else None
		if entry is None or core.validate_entry(entry):
			return _fail(self, core.state.error or "That shortcut can't be changed")
		_extra_keymaps.add(entry["keymap"]["name"])
		self.keymap = entry["keymap"]["name"]
		return context.window_manager.invoke_props_dialog(self, width=360, confirm_text="Change Keymap")

	def draw(self, context):
		self.layout.prop(self, "keymap")

	def execute(self, context):
		spec = core.keymap_spec(self.keymap)

		def change(data):
			entry = next((e for i, e in enumerate(data["entries"]) if core.entry_key(e, i) == self.entry_id), None)
			if entry is None:
				raise core.ShortcutError("That shortcut no longer exists")
			entry["keymap"] = {"name": spec[0], "space_type": spec[1], "region_type": spec[2]}
			entry["modified"] = core._now()

		try:
			core.edit(change)
		except core.ShortcutError as error:
			return _fail(self, error)
		return {'FINISHED'}


###########################################################################
# Import shortcuts saved natively in userpref.blend

_candidates = []


class PRODUCTIONKIT_PG_shortcut_layer_candidate(bpy.types.PropertyGroup):
	name: bpy.props.StringProperty()
	selected: bpy.props.BoolProperty(default=True)
	index: bpy.props.IntProperty()


def native_customisations():
	"""Items the user changed or added natively (Preferences > Keymap): [{keymap, id, operator, properties, event, text}]"""
	own = core._own_signatures()
	found = []
	for km in _keyconfig_user().keymaps:
		if km.is_modal:
			continue
		for kmi in km.keymap_items:
			if not (kmi.is_user_modified or kmi.is_user_defined) or not kmi.active or not kmi.idname:
				continue
			if (km.name, kmi.idname, core._kmi_event_tuple(kmi)) in own:
				continue
			event = core.event_from_kmi(kmi)
			found.append({
				"keymap": (km.name, km.space_type, km.region_type), "id": kmi.id, "signature": core._kmi_event_tuple(kmi), "operator": kmi.idname,
				"properties": core.properties_to_json(kmi.properties), "event": event,
				"text": "{}: {}  {}".format(km.name, kmi.name or kmi.idname, core.event_text(event)),
			})
	return found


def _keyconfig_user():
	return bpy.context.window_manager.keyconfigs.user


class PRODUCTIONKIT_OT_shortcut_layer_import_native(bpy.types.Operator):
	"""Move shortcuts you changed in Preferences > Keymap into the shortcut layer"""
	bl_idname = "productionkit.shortcut_layer_import_native"
	bl_label = "Import Native Customisations"
	bl_options = {'INTERNAL'}

	candidates: bpy.props.CollectionProperty(type=PRODUCTIONKIT_PG_shortcut_layer_candidate)
	restore: bpy.props.BoolProperty(name="Restore the originals", default=False,
		description="Also put the native shortcuts back to Blender's defaults (or delete the ones you added), so they don't double up")

	def invoke(self, context, event):
		if not core.can_write():
			return _fail(self, core.state.error or "The shortcut layer can't be edited right now")
		_candidates[:] = native_customisations()
		if not _candidates:
			self.report({'INFO'}, "No native shortcut customisations found")
			return {'CANCELLED'}
		self.candidates.clear()
		for index, item in enumerate(_candidates):
			entry = self.candidates.add()
			entry.name, entry.index = item["text"], index
		return context.window_manager.invoke_props_dialog(self, width=560, confirm_text="Import")

	def draw(self, context):
		layout = self.layout
		layout.label(text="Move these into the shortcut layer:")
		for entry in self.candidates:
			layout.prop(entry, "selected", text=entry.name)
		layout.prop(self, "restore")

	def execute(self, context):
		chosen = [_candidates[c.index] for c in self.candidates if c.selected and c.index < len(_candidates)]
		if not chosen:
			return {'CANCELLED'}
		skipped = []

		def change(data):
			for item in chosen:
				entry = core.make_entry(item["keymap"], item["operator"], item["properties"], item["event"])
				problem = core.validate_entry(entry)
				if problem:
					skipped.append(f"{item['text']} ({problem})")
				else:
					data["entries"].append(entry)

		try:
			core.edit(change)
		except core.ShortcutError as error:
			return _fail(self, error)
		if self.restore:
			for item in chosen:
				# Applying the layer rebuilds the user keymaps, so find the item again by id, or by what it does
				km = _keyconfig_user().keymaps.get(item["keymap"][0])
				kmi = next((i for i in km.keymap_items if i.id == item["id"] or (
					i.idname == item["operator"] and core._kmi_event_tuple(i) == item["signature"] and (i.is_user_modified or i.is_user_defined))), None) if km else None
				if kmi is None:
					continue
				if kmi.is_user_defined:
					km.keymap_items.remove(kmi)
				else:
					km.restore_item_to_default(kmi)
		self.report({'WARNING' if skipped else 'INFO'}, "Imported {} shortcut(s)".format(len(chosen) - len(skipped)) + (f", skipped: {'; '.join(skipped)}" if skipped else ""))
		return {'FINISHED'}


###########################################################################
# Right-click menu on buttons

def entry_for_button(idname, properties_json):
	"""The layer entry that does exactly what this button does (same operator and properties)"""
	for index, entry in enumerate(core.entries()):
		if isinstance(entry, dict) and entry.get("operator") == idname and not core.validate_entry(entry) and (entry.get("properties") or {}) == properties_json:
			return entry, core.entry_key(entry, index)
	return None, ""


def native_shortcut(context, operator, properties, button=None):
	"""(keymap, item) of a native shortcut that runs this command with these properties, or (None, None). Operator buttons
	ask Blender; property, menu and panel commands are matched by their properties (data_path or name)."""
	kcs = context.window_manager.keyconfigs
	own = core._own_signatures()
	found = []
	if button is not None:
		try:
			found = [kcs.find_item_from_operator(idname=operator, properties=button)]
		except (TypeError, RuntimeError):
			found = []
	elif kcs.user is not None:
		for km in kcs.user.keymaps:
			if km.is_modal:
				continue
			for kmi in km.keymap_items:
				if kmi.idname == operator and kmi.active and core.properties_to_json(kmi.properties) == properties:
					found.append((km, kmi))
	for km, kmi in found:
		if kmi is not None and (km.name, kmi.idname, core._kmi_event_tuple(kmi)) not in own:
			return km, kmi
	return None, None


def _draw_target(layout, context, operator, properties, label="", variant="", keymap="", button=None):
	"""Assign, or Change and Remove, for one command a button can have. `variant` tells several apart (Pie Menu, X)."""
	suffix = f" ({variant})" if variant else ""
	entry, key = entry_for_button(operator, properties)
	if entry is None:
		assign = layout.operator("productionkit.shortcut_layer_assign", text="Assign Layer Shortcut…" + suffix, icon='KEY_HLT')
		assign.entry_id, assign.keymap = "", keymap
	else:
		event = core.effective_event(entry)[0]
		assign = layout.operator("productionkit.shortcut_layer_assign", text="Change Layer Shortcut…{} ({})".format(suffix, core.event_text(event)), icon='KEY_HLT')
		assign.entry_id, assign.keymap = key, ""  # an existing shortcut keeps its keymap
		layout.operator("productionkit.shortcut_layer_remove", text="Remove Layer Shortcut" + suffix, icon='X').entry_id = key
	assign.operator, assign.props_json, assign.label = operator, json.dumps(properties), label
	km, kmi = native_shortcut(context, operator, properties, button)
	if kmi is not None:
		row = layout.row()
		row.enabled = False
		row.label(text="Native shortcut{}: {} ({})".format(suffix, core.event_text(core.event_from_kmi(kmi)), km.name))


def _hint(layout, text):
	row = layout.row()
	row.enabled = False
	row.label(text=text, icon='INFO')


def draw_button_context_menu(self, context):
	"""Appended to Blender's right-click button menu: nothing else in the menu is replaced or redrawn.
	Operator buttons get a shortcut for the operator, checkboxes and dropdowns a context toggle or enum menu (like
	Blender's own Assign Shortcut). Menu, popover and asset shelf buttons don't tell Python what they open, so they get
	a search for it."""
	try:
		button = getattr(context, "button_operator", None)
		prop = getattr(context, "button_prop", None)
		layout = self.layout
		if button is not None:
			idname = core.operator_idname(button)
			if not idname or idname.startswith("productionkit.shortcut_layer"):
				return
			layout.separator()
			_draw_target(layout, context, idname, core.properties_to_json(button), button=button)
		elif prop is not None:
			targets, problem = core.property_targets(context, getattr(context, "button_pointer", None), prop)
			if not targets and not problem:
				return
			layout.separator()
			for target in targets:
				_draw_target(layout, context, target["operator"], target["properties"], target["label"], target["variant"], target["keymap"])
			if problem:
				_hint(layout, problem)
		else:
			layout.separator()
			layout.operator("productionkit.shortcut_layer_add", text="Assign Layer Shortcut to a Menu or Panel…", icon='KEY_HLT').ui_only = True
	except Exception as error:
		print(f"Error in Production Kit shortcut layer menu: {error}")


###########################################################################
# Preferences

class PRODUCTIONKIT_PG_shortcut_layer_ui(bpy.types.PropertyGroup):
	filter_text: bpy.props.StringProperty(name="Filter", description="Show shortcuts whose name, command, keymap or keys contain this text", options={'TEXTEDIT_UPDATE'})
	filter_kind: bpy.props.EnumProperty(name="Show", items=[
		('ALL', "All", "Every shortcut"),
		('CONFLICTS', "Conflicts", "Shortcuts that override, are blocked by, or duplicate another"),
		('UNAVAILABLE', "Unavailable", "Shortcuts for commands that aren't registered, or entries that are invalid"),
		('DISABLED', "Disabled", "Shortcuts switched off"),
	], default='ALL')
	collapsed: bpy.props.StringProperty(description="Keymap groups that are hidden")


class PRODUCTIONKIT_MT_shortcut_layer_more(bpy.types.Menu):
	bl_label = "Shortcut Layer"
	bl_idname = "PRODUCTIONKIT_MT_shortcut_layer_more"

	def draw(self, context):
		layout = self.layout
		layout.operator("productionkit.shortcut_layer_backup", icon='FILE_TICK')
		layout.operator("productionkit.shortcut_layer_recovery", text="Restore Backup…", icon='RECOVER_LAST').restore_only = True
		layout.separator()
		layout.operator("productionkit.shortcut_layer_import_native", text="Import Native Customisations…", icon='IMPORT')
		layout.operator("productionkit.shortcut_layer_export", text="Export…", icon='EXPORT')


def _matches(entry, key, ui):
	status, kind = core.state.status.get(key, {}), ui.filter_kind
	if kind == 'CONFLICTS' and key not in core.state.conflicts:
		return False
	if kind == 'UNAVAILABLE' and not (status.get("invalid") or status.get("unresolved")):
		return False
	if kind == 'DISABLED' and entry.get("enabled", True) is not False:
		return False
	text = ui.filter_text.strip().lower()
	if text:
		haystack = " ".join(str(entry.get(k, "")) for k in ("label", "operator"))
		keymap = entry.get("keymap")
		haystack += " " + (keymap.get("name", "") if isinstance(keymap, dict) else "")
		if not core.validate_entry(entry):
			haystack += " " + core.event_text(core.effective_event(entry)[0])
		if text not in haystack.lower():
			return False
	return True


def _hyper_available(kmi):
	"""Like Preferences > Keymap: the Hyper toggle only shows where the system has the key, or when it is already set"""
	if bpy.app.background:  # no windowing system to ask: the query crashes Blender
		return kmi.hyper == 1
	try:
		from _bpy import _wm_capabilities
		return bool(_wm_capabilities()['KEYBOARD_HYPER_KEY']) or kmi.hyper == 1
	except (ImportError, KeyError):
		return kmi.hyper == 1


def _draw_entry_details(layout, entry, kmi):
	"""The expanded part of a row: the same event and operator property widgets as Preferences > Keymap"""
	box = layout.box()
	split = box.split(factor=0.4)
	column = split.column()
	column.label(text=entry["operator"])
	column.operator("productionkit.shortcut_layer_keymap", text=entry["keymap"]["name"] + "…", icon='PREFERENCES').entry_id = entry["id"]
	column = split.column()
	row = column.row(align=True)
	row.prop(kmi, "type", text="", event=True)
	row.prop(kmi, "value", text="")
	repeat = row.row(align=True)
	repeat.active = kmi.value in {'ANY', 'PRESS'}
	repeat.prop(kmi, "repeat", text="Repeat")
	if kmi.value == 'CLICK_DRAG':
		column.prop(kmi, "direction")
	row = column.row(align=True)
	row.scale_x = 0.75
	row.prop(kmi, "any", toggle=True)
	row.prop(kmi, "shift_ui", toggle=True)
	row.prop(kmi, "ctrl_ui", toggle=True)
	row.prop(kmi, "alt_ui", toggle=True)
	row.prop(kmi, "oskey_ui", text={"darwin": "Cmd", "win32": "Win"}.get(core.current_platform(), "OS"), toggle=True)
	if _hyper_available(kmi):
		row.prop(kmi, "hyper_ui", text="Hyper", toggle=True)
	row.prop(kmi, "key_modifier", text="", event=True)
	box.template_keymap_item_properties(kmi)


def _draw_entry(layout, entry, key, kmi):
	"""One shortcut. `kmi` is the layer's own keymap item for it (None when it isn't applied: switched off, invalid or
	unavailable). The key field is Blender's own, the one Preferences > Keymap uses: click it, press the keys."""
	valid = not core.validate_entry(entry)
	enabled = entry.get("enabled", True) is not False
	expanded = kmi is not None and kmi.show_expanded
	column = layout.column(align=True)
	split = (column.box() if expanded else column.column()).split(factor=0.55)
	row = split.row(align=True)
	if kmi is not None:
		row.prop(kmi, "show_expanded", text="", emboss=False)
	else:
		row.label(text="", icon='BLANK1')
	row.operator("productionkit.shortcut_layer_toggle", text="", emboss=False,
		icon='CHECKBOX_HLT' if enabled else 'CHECKBOX_DEHLT').entry_id = key
	row.alert = kmi is not None and kmi.type == 'NONE'
	row.label(text=str(entry.get("label") or entry.get("operator") or "Invalid entry"))
	row = split.row(align=True)
	if kmi is not None:
		row.prop(kmi, "type", text="", full_event=True)
	else:
		row.label(text=core.event_text(core.effective_event(entry)[0]) if valid else "")
	icon = core.entry_icon(key)
	if icon:
		row.operator("productionkit.shortcut_layer_info", text="", icon=icon, emboss=False).entry_id = key
	else:
		row.label(text="", icon='BLANK1')
	row.operator("productionkit.shortcut_layer_remove", text="", icon='X', emboss=False).entry_id = key
	if expanded:
		_draw_entry_details(column, entry, kmi)


def _platform_pairs():
	"""(recorded platform, this platform) for every other platform that appears in the file"""
	here = core.current_platform()
	seen = {e.get("recorded_on") for e in core.entries() if isinstance(e, dict) and isinstance(e.get("recorded_on"), str)}
	for key in core.state.data.get("modifier_translation", {}):
		seen.update(part for part in key.split(">") if part)
	return [(platform, here) for platform in sorted(seen - {here}) if platform]


def draw_preferences(layout, context):
	"""The Shortcut Layer section of the Production Kit preferences"""
	ui = context.window_manager.productionkit_shortcut_layer
	state = core.state

	row = layout.row()
	row.operator("productionkit.shortcut_layer_toggle", text="Shortcut Layer", emboss=False,
		icon='CHECKBOX_HLT' if state.data.get("enabled", True) else 'CHECKBOX_DEHLT').entry_id = ""
	if core.conflict_count():
		right = row.row()
		right.alignment = 'RIGHT'
		right.label(text=str(core.conflict_count()), icon='ERROR')

	row = layout.row(align=True)
	row.label(text=core.file_path())
	row.operator("wm.path_open", text="Open Folder", icon='FILE_FOLDER').filepath = core.directory()
	row.operator("productionkit.shortcut_layer_reload", text="Reload", icon='FILE_REFRESH')
	row.menu("PRODUCTIONKIT_MT_shortcut_layer_more", text="", icon='DOWNARROW_HLT')

	if state.mode != core.MODE_OK:
		box = layout.box()
		box.label(text=state.error, icon='ERROR')
		if state.mode in (core.MODE_CORRUPT, core.MODE_SKIPPED):
			box.operator("productionkit.shortcut_layer_recovery", text="Recovery…", icon='RECOVER_LAST')
	elif core.file_changed_on_disk():
		layout.label(text="The file changed on disk. Reload to use the new shortcuts.", icon='INFO')

	for source, target in _platform_pairs():
		row = layout.row(align=True)
		rule = core.get_rule(state.data, source, target)
		row.label(text="Platform rule: {} → {}: {}".format(core.platform_name(source), core.platform_name(target), describe_rule(rule)))
		for preset, text in (('SAME', "Same keys"), ('SWAP', "Swap Ctrl and Cmd")):
			button = row.operator("productionkit.shortcut_layer_rule_preset", text=text, depress=rule == RULE_PRESETS[preset])
			button.source, button.target, button.preset = source, target, preset
		edit = row.operator("productionkit.shortcut_layer_rule", text="Edit…")
		edit.source, edit.target = source, target

	row = layout.row(align=True)
	row.prop(ui, "filter_text", text="", icon='VIEWZOOM')
	row.prop(ui, "filter_kind", text="")
	row.operator("productionkit.shortcut_layer_add", text="Add", icon='ADD')

	# Keys and properties edited in the rows below change the layer's keymap items directly: save them right after this draw
	if core.items_changed():
		core.request_sync()
	if state.sync_error:
		layout.label(text=state.sync_error, icon='ERROR')
	items = core.applied_items()

	groups = {}
	for index, entry in enumerate(core.entries()):
		key = core.entry_key(entry, index)
		if not isinstance(entry, dict) or not _matches(entry, key, ui):
			continue
		keymap = entry.get("keymap")
		name = keymap["name"] if isinstance(keymap, dict) and isinstance(keymap.get("name"), str) else "Invalid"
		groups.setdefault(name, []).append((str(entry.get("label", "")).lower(), entry, key))
	hidden = ui.collapsed.split("\n")
	for name in sorted(groups):
		open_group = name not in hidden or ui.filter_text.strip() != ""
		layout.operator("productionkit.shortcut_layer_toggle_group", text=name, emboss=False,
			icon='TRIA_DOWN' if open_group else 'TRIA_RIGHT').group = name
		if open_group:
			column = layout.column(align=True)
			for _sort, entry, key in sorted(groups[name], key=lambda item: item[0]):
				_draw_entry(column, entry, key, items.get(key))
	if not groups:
		layout.label(text="No shortcuts yet. Right-click a button and choose Assign Layer Shortcut, or use Add." if not core.entries() else "No shortcuts match the filter.")


###########################################################################
# Registration

classes = (
	PRODUCTIONKIT_PG_shortcut_layer_candidate,
	PRODUCTIONKIT_PG_shortcut_layer_ui,
	PRODUCTIONKIT_OT_shortcut_layer_assign,
	PRODUCTIONKIT_OT_shortcut_layer_confirm,
	PRODUCTIONKIT_OT_shortcut_layer_remove,
	PRODUCTIONKIT_OT_shortcut_layer_toggle,
	PRODUCTIONKIT_OT_shortcut_layer_info,
	PRODUCTIONKIT_OT_shortcut_layer_toggle_group,
	PRODUCTIONKIT_OT_shortcut_layer_reload,
	PRODUCTIONKIT_OT_shortcut_layer_backup,
	PRODUCTIONKIT_OT_shortcut_layer_export,
	PRODUCTIONKIT_OT_shortcut_layer_recovery,
	PRODUCTIONKIT_OT_shortcut_layer_rule_preset,
	PRODUCTIONKIT_OT_shortcut_layer_rule,
	PRODUCTIONKIT_OT_shortcut_layer_add,
	PRODUCTIONKIT_OT_shortcut_layer_keymap,
	PRODUCTIONKIT_OT_shortcut_layer_import_native,
	PRODUCTIONKIT_MT_shortcut_layer_more,
)


def register():
	for cls in classes:
		bpy.utils.register_class(cls)
	bpy.types.WindowManager.productionkit_shortcut_layer = bpy.props.PointerProperty(type=PRODUCTIONKIT_PG_shortcut_layer_ui)
	bpy.types.UI_MT_button_context_menu.append(draw_button_context_menu)


def unregister():
	bpy.types.UI_MT_button_context_menu.remove(draw_button_context_menu)
	del bpy.types.WindowManager.productionkit_shortcut_layer
	for cls in reversed(classes):
		bpy.utils.unregister_class(cls)
	_operator_cache.clear()
	_ui_cache.clear()
	_search_cache.clear()

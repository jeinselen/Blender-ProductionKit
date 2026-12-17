# Launch Production Kit — General Blender Utilities

![3D render of an abstract P-shaped logo made up of blocks with some rounded corners in soft blues, text in the image reads Production Kit from the Mograph team at Launch by NTT DATA](images/ProductionKit.jpg)

Collection of animation and scene management tools for Blender 5.2+

## Features:

- ### Asset Preview

  - Render asset previews using the scene render engine and settings

- ### Audio Waveforms

  - Renders audio clips from the Sequencer (including child and parent sequences) as waveforms in the Dope Sheet, Timeline, Graph Editor, and NLA views (requires local [FFmpeg](https://ffmpeg.org/) installation feature is disabled if not set in the preferences)

    ![Screenshot-AudioWaveforms](images/Screenshot-AudioWaveforms.png)

- ### BPM Overlay

  - Draws beat and measure markers over the Dope Sheet, Timeline, Graph Editor, NLA, and Sequencer, with configurable BPM, time signature, colors, shapes, and offset (makes animating to music _much_ easier)

    ![Screenshot-BPM](images/Screenshot-BPM.png)

- ### Color Palette

  - Creates a color palette in the 3D Viewport sidebar using plain text storage for easy transport

    ![Screenshot-ColorPalette](images/Screenshot-ColorPalette.png)

- ### Cycle Transforms

  - Adds a *Cycle Item Transforms* command to the Object > Transform menu that switches the location, rotation, and scale values for two or more selected objects

    ![Screenshot-CycleTransform](images/Screenshot-CycleTransform.png)

- ### Driver Functions

  - Adds custom value drivers and a GUI for setting them up more easily

    - `curveAtTime('Cube', 0, frame-10)`
      - Object name, animation channel, sample time (shown above is a 10 frame delay)
    - `ease(frame/60, 'inv_cubic', 'inout')`
      - Input value (expects range 0-1), interpolation type (images below), easing (`in`, `out`, `inout`)
      - Easing functions adapted from the work of [Robert Penner](https://easings.net/)
    
    ![Interpolation-Regular](images/Interpolation-Regular.jpg)
    
    ![Interpolation-Overshoot](images/Interpolation-Overshoot.jpg)
    
    ![Interpolation-Inverted](images/Interpolation-Inverted.jpg)
    
    - `hash('{project}')`
      - Generates hash value based on input string (often useful for changing seed values, supports variables {project}, {scene}, and {viewlayer})
    - `lerp(0.0, 1.0, 0.5)`
      - Value A, value B, linear mix between them (expects range 0-1)
    - `markerValue('marker_1', True, True, True, 2.0, 0.0, 1.0, 'inv_cubic', 'inout')`
      - Gets the frame value or relative timeline of the first marker that matches the string by name
      - Required: marker name
      - Optional: static or relative time, frames or seconds, extended or clamped, duration in seconds, start value, end value, interpolation type, easing (in, out, inout)
    - `markerPrev('marker_', True, True, True, 2.0, 0.0, 1.0, 'inv_cubic', 'inout')`
      - Gets the frame value or relative timeline of the closest marker at or before the current time
      - Optional: filter by string content (any name if empty), static or relative time, frames or seconds, extended or clamped range, duration in seconds, start value, end value, interpolation type, easing (in, out, inout)
    - `markerNext('marker_', True, True, True, 2.0, 0.0, 1.0, 'inv_cubic', 'inout')`
      - Gets the frame value or relative timeline of the closest marker at or before the current time
      - Optional: filter by string content (any name if empty), static or relative time, frames or seconds, extended or clamped range, duration in seconds, start value, end value, interpolation type, easing (in, out, inout)
    - `markerRange('marker_1', 'marker_2', 'clamp', 0.0, 1.0, 'inv_cubic', 'inout')`
      - Returns a value scaled between two markers in the timeline
      - Required: starting marker, ending marker
      - Optional: mode (`extend`, `clamp`, or `switch`), start value, end value, interpolation type (same as listed above in the `ease()` documentation), easing direction (`in`, `out`, `inout`)
        - Use the "Update Legacy Drivers" button in the Utilities sub-section to automatically find and fix outdated drivers (previous versions of this extension used simpler clamp=True, and projects may need to be updated)
    - `markerMatch(self, 'collection', 'clamp', 0.0, 1.0, ease_type='inv_cubic', direction='inout')`
      - Returns a value based on the nearest marker at or before the current time matching the name of the item or its collections (super helpful for using markers to define timeline segments)
      - Required: self
        - `Use Self` _must_ be enabled in the driver panel or the driver will fail
        - Use the context menu on any property field to `Add Marker Match Driver`; this sets up a new driver with `Use Self` enabled along with all the settings defined in the UI panel
        - Copying the driver text is still possible from the UI panel _but it cannot toggle the appropriate setting_, which would need to be manually changed in the edit driver popup panel
      - Optional: name source (`item`, `collection`, or `collections`), output mode (`switch`, `frame`, `extend`, or `clamp`), value A, value B, interpolation type, easing (`in`, `out`, `inout`)
        - Use the "Update Legacy Drivers" button in the Utilities sub-section to automatically find and fix outdated drivers (optionally update generic markerMatch(self) drivers; previous versions defaulted to 'switch' but now use 'frame')
    - `random(0.0, 1.0, frame)`
      - Returns a random value within the specified range based on input seed
      - Required: value A (range minimum), value B (range maximum), seed (any float value)
    - `wiggle(2.0, 1.0, 3.0, 5.0)`
      - Over time returns an interpolating value within an amplitude range (-/+)
      - Required: frequency (speed of the value changes), amplitude (value range), octaves (number of overlaid frequencies, noise detail), seed (any float value)
    
    ![Screenshot-DriverFunctions4](images/Screenshot-DriverFunctions.png)

  - #### Utilities

    - **Find & Replace:** replaces a string across all timeline marker names and driver expressions in the file at once
    - **Update Legacy Drivers:** scans the whole file and rewrites outdated `markerRange()` and `markerMatch()` expressions to the current argument format; only outdated expressions are touched, so it is safe to re-run. The *Plain Match → Switch* option (on by default) also upgrades bare `markerMatch(self)` / `markerMatch(self, 'source')` drivers, which originally defaulted to *switch* mode before — leave this setting off for files that intentionally use the new *frame* mode
    - **Delete Orphaned Drivers:** finds drivers whose target property no longer exists (for example, left behind when a Geometry Nodes socket or custom property is removed) and optionally delete them (this clears the `Invalid driver` warnings such orphans print to the console on file load)

- ### Driver Pickwhip

  - Adds the native driver eyedropper feature to property context menus (still exists, but hidden after Blender 2.79)
  - Adds `Arm as Driver Destination` and `Connect to Armed Driver Destination` to property context menus
    - Arm a property to link it to a source value, navigate freely (other objects, scenes, editors), then right-click the source property to create the driver (allows for UI navigation, unlike Blender's built-in driver eyedropper)

- ### Easing Adjust

  - Sidebar panel for `Graph Editor` and `Dope Sheet` with keyframe easing overrides
    - Incoming/outgoing X and Y values (or symmetric mode)
    - Flat and angled ease presets
    - Quick handle type resets

- ### Math Expression Nodes

  - Type a Python math expression in the node editor sidebar and generate a node group from it (Geometry, Shader, and Compositor node editors)
  - The group can be renamed freely. The source expression is stored as a custom property (`productionkit_expression`) on the node group itself, so files stay intact when opened and saved without this extension
  - Select a single expression group node (or enter the group) to edit its expression and press *Update Group*; the group is updated in place, so existing connections are kept (inputs are matched by name, then by position, so renaming `a` to `k` keeps its links)
  - Name and expression fields are shown for a new group; when a previously generated group is selected (or entered) they switch to that group's name and stored source. The expression is checked when the field is committed (Enter or clicking away), with the error or detected inputs shown below it
  - A one-line field is used for entry; the *Paste Python* button converts multi-line code from the clipboard into one line (newlines are stored as `\n`)
  - Inputs are float or vector. Expressions use the variable names in order of first use (`.x` `.y` `.z` or vector-only functions like `length()` make a variable a vector). With a `def` header the arguments become the inputs, with optional types and defaults: `def mix_pos(a, v: vector = (0, 0, 1)):`
  - Supported syntax: numbers, `+ - * / // % **`, comparisons, `and` / `or` / `not`, `a if c else b`, vectors as `(x, y, z)`, assignments (`a, b = 1, 2` and `t -= 1`), `if` / `elif` / `else` with `return`
    - Both sides of a condition are always evaluated (as with any node mix), and conditions are 0/1 values
  - Functions: `sin cos tan asin acos atan atan2 sinh cosh tanh sqrt exp log log2 log10 pow abs floor ceil trunc fract sign round radians degrees fmod min max hypot clamp lerp smoothstep snap wrap pingpong`, plus vector functions `dot cross length normalize distance reflect refract project faceforward`; constants `pi tau e`
  - Example: `4 * t ** 3 if t < 0.5 else 1 - pow(-2 * t + 2, 3) / 2`

- ### Node Layout

  - Menu and sidebar panel for node editors; set node width (nearest preset or 140/200/320), align selected nodes (left, right, top, or bottom), and reset node location to the origin (none of this is remotely necessary...it's just to scratch an OCD itch when laying out nodes!)

- ### Project Versioning

  - Quick shortcuts for saving numbered project files in an archive location

    ![Screenshot-ProjectVersion](images/Screenshot-ProjectVersion.png)

- ### Sequence Scene Link

  - Per-workspace option to lock the Sequence view to the globally active scene (inverts the standard Blender system that keeps the Sequence view independent of active scene, and changes active scene based on the current frame in the Sequence)

- ### Shortcut Layer

  - Keeps custom keyboard shortcuts in a plain `productionkit_shortcuts.json` file next to `userpref.blend` in each Blender version's `config` folder, so a factory reset, corrupted preferences, or extension change won't erase everything
  - Shortcuts are applied as a runtime layer over the Blender keymap; nothing is applied when the extension is disabled or removed, and files can be independently backed up, diffed in Git, or synced between macOS and Linux systems
  - Right-click any button and choose **Assign Layer Shortcut…**, press the keys, and check the conflict preview (Blender's own right-click items stay as they are)
  - Custom shortcuts stored in this layer can be reviewed and edited in the Preferences > Add-ons > Launch Production Kit panel
    - Dropdown menu allows you to backup or export the shortcut layer file and import shortcuts from a Blender Preferences > Keycap file
    - Search, filter by status, and add new shortcuts to the layer for any command, menu, pie menu, panel or asset shelf
    - Any conflicting keyboard shortcuts will display a warning icon with a tooltip describing the conflict (the layer will override Blender shortcuts except for layer shortcuts limited to a specific area; Blender global shortcuts load after the layer and will override instead)
  - Shortcuts recorded on another system (MacOS, Linux, Windows) are translated with modifier rules you set (same keys or swap Ctrl and Cmd)
  - If the JSON source file is damaged, an alert should popup with the option to choose a backup to restore (the last 10 versions are backed up automatically) or carry on without custom shortcuts for the session (either way, the damaged file is preserved for manual editing if needed)
  - Modal keymaps (the keys inside Grab, Knife and other tools while they run) aren't supported

- ### Strip Time

  - Sidebar panel and hotkeys for the Squence view
    - Snap selected strip start or end to the playhead or timeline range (variations of `[`, `]`, and `Shift` to keep offsets)
    - Numeric start, end, trim in, and trim out values

- ### Transfer to Scene

  - Adds *Move to Scene*, *Copy to Scene*, and *Link to Scene* submenus to the Outliner context menu for moving, duplicating, or linking selected objects and collections between scenes

    ![Screenshot-TransferToScene](images/Screenshot-TransferToScene.png)

- ### Update Images

  - Sidebar panel in the Shader Editor and Image Editor

    - `Reload all` manually update all texture sources from disk ([Auto Reload](https://extensions.blender.org/add-ons/auto-reload/) is a more advanced alternative)
    - `Replace all` find & replace a string in all image file names (easily)
    - `Reformat all` set colour space and alpha mode based on the names of texture files (for example, files that contain the string "normal" can be batch-processed to use a non-color space) and formatting patterns are stored in a custom list per-project
    
    ![Screenshot-UpdateImages](images/Screenshot-UpdateImages.png)

- ### Vertex Location Keyframes

  - Adds keyframes to items using the vertex positions of a selected mesh

    ![Screenshot-VertexKeyframes](images/Screenshot-VertexKeyframes.png)

- ### Viewport Shading

  - Adds viewport shading options to the View menu along with number pad shortcuts

    ![Screenshot-ViewportShading](images/Screenshot-ViewportShading.png)



## Installation via Extensions Platform:

- Go to Blender Preferences > Get Extensions > Repositories > **＋** > Add Remote Repository
- Set the URL to `https://jeinselen.github.io/Launch-Blender-Extensions/index.json`
- Enable `Check for Updates on Start`
- Filter the available extensions for "Launch" and install as needed



## Installation via Drag-and-Drop:

- Click and drag one of the file links from the [repository list page](https://jeinselen.github.io/Launch-Blender-Extensions/) into Blender



## Installation via Download:

- Download the .zip file
- Drag-and-drop the file into Blender

These latter two methods will not connect to the centralised repository here on GitHub and updates will not be automatically available. If you don't need easy updates, don't want GitHub servers to be pinged when you start up Blender, or would just like to try some extensions without adding yet another repository to your Blender settings, this is the option for you.



## Changelog:

### 0.4.x (unreleased)

- **Shortcut Layer:** new feature that stores custom keyboard shortcuts in `productionkit_shortcuts.json` outside `userpref.blend` and the extension folder, with a right-click Assign Layer Shortcut for command, checkbox, dropdown, menu and panel buttons, a search for any command, menu, pie menu, panel or asset shelf, conflict icons, cross-platform modifier rules, atomic writes with backups, and recovery for damaged files. Adds `productionkit.shortcut_layer_*` operators (internal; used by the menus and preferences)
- **Naming convention pass (breaking):** settings, preferences, and operators now follow a consistent `<feature>_<action>` pattern
  - Operator renames (Blender can't migrate these, so custom keymaps, Quick Favorites, and scripts that use the old names need to be updated):
  - `productionkit.copy_to_clipboard` → `productionkit.driver_copy_text`
  - `productionkit.add_marker_match_driver` → `productionkit.driver_add_marker_match`
  - `productionkit.find_replace_marker_expression` → `productionkit.driver_find_replace_marker`
  - `productionkit.update_legacy_drivers` → `productionkit.driver_update_legacy`
  - `productionkit.delete_orphaned_drivers` → `productionkit.driver_delete_orphaned`
  - `productionkit.arm_driver_destination` → `productionkit.driver_pickwhip_arm`
  - `productionkit.connect_driver_source` → `productionkit.driver_pickwhip_connect`
  - `productionkit.clear_driver_destination` → `productionkit.driver_pickwhip_clear`
  - `productionkit.regenerate_waveforms` → `productionkit.waveform_regenerate`
  - `productionkit.set_node_width` → `productionkit.node_layout_set_width`
  - `productionkit.align_node_location` → `productionkit.node_layout_align_location`
  - `productionkit.set_node_location_origin` → `productionkit.node_layout_set_origin`
  - `productionkit.save_project_version` → `productionkit.version_save`
  - `productionkit.snap_strip_time` → `productionkit.strip_time_snap`
  - `productionkit.reload_images` → `productionkit.image_reload`
  - `productionkit.reformat_images` → `productionkit.image_reformat`
  - `productionkit.swap_image_path_strings` → `productionkit.image_path_swap`
  - `productionkit.replace_image_paths` → `productionkit.image_path_replace`
  - `productionkit.set_vertex_location_keyframes` → `productionkit.vertex_location_keyframes`
  - `productionkit.set_viewport_shading` → `productionkit.viewport_shading_set`
  - Add-on preferences were renamed and their values are copied automatically on first load (nothing resets): `images_category_*` → `image_category_*`, `drivers_category_view3d` → `driver_category_view3d`, `keyframes_category_view3d` → `vertex_location_category_view3d`, `overlays_category_*` → `timeline_category_*`, `version_keepbackup` → `version_keep_backup`
  - No scene settings were renamed, so project files need no changes
- **Curve at Time:** the channel dropdown now remembers the F-curve by data path and array index, so the choice stays on the same curve when the active object changes (previously saved channel selections reset to the first curve once)
- **Fixed:** opening files no longer adds empty system property groups to every scene and workspace

## Notes:

Software is provided as-is with no warranty or provision of suitability. These are internal tools and are shared because we want to support an open community. Bug reports are welcomed, but we cannot commit to fixing or adding features. Not all features may be actively maintained, as they're updated on an as-needed basis.

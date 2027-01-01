<img src="bf2map/icon/excavator.svg" width="96" alt="">

# PR Portable Map Editor

A standalone Windows program for making Battlefield 2 / Project Reality maps: terrain, roads with junctions, fields, plants, objects,
gameplay, sky, sounds and minimap. It also compiles the terrain, its textures and the plant atlases, and bakes the lightmaps.

## Download and start

1. Install [Python](https://www.python.org/downloads/) 3.11 or newer and tick **Add python.exe to PATH** in the installer.
2. On the repository page click **Code > Download ZIP** and unpack the file.
3. Double-click `start.bat`. The first time it installs the libraries, later it starts right away.

**Help > Create desktop shortcut** makes a shortcut with the excavator icon. You can also drag a map folder onto `start.bat`.
The game files are not included: you need your own Project Reality and BF2Editor.

### Updates

At startup the program checks GitHub for a newer version and then shows a blue button in the top right corner. One click downloads it,
checks that it starts, replaces the program files and restarts. Maps, settings, groups and backups stay, and the previous version is kept in
`.update/old`. You can turn the check off in the **Help** menu. It only downloads files from this repository and sends nothing
about you or your maps. Your own changes to the program code will be replaced.

To publish a new version, add an entry with a higher number at the top of `history` in `version.json` and the same one in `wersja.json`,
which versions up to 1.5 still read, then push to `main`. Pushing code alone offers nothing to anyone. No GitHub release is needed.

Versions up to 1.5 used Polish file names. The program renames its own files at startup, and those of a map the first time you save it.

> Maps made with this program have not been tested in BF2Editor or in the game yet. Work on a copy and report what breaks.

Explanations are behind the small square question marks: point at one or click it.

## Typical workflow

1. **File > New map from a real place**: paste coordinates or a Google Maps link, click Preview, then Create map.
   The preview shows the playable area (primary) and the surroundings (secondary) with a scale in metres and real heights above sea level.
   The place can be made smaller or larger than in reality, turned one degree at a time, and taken from your own map files (see “Geographic data”).
   For a ready file (`.raw`, 16-bit `.png`, `.tif`) choose **New map from a heightmap**.
   To start from scratch choose **New blank map**: set the size, the height of the plain, the ground and, if you want, the water level.
   New maps have a height every metre. The old sizes are still on the list, marked “legacy” (see “Heightmap resolution”).
2. **Terrain > Height range and water level**: the lowest and highest point of the map in metres.
3. **Terrain** section: raise/lower, smooth, flatten, roughen, even ramp. **Ground** section: ground detail and colour.
   Trenches and craters: **Sharp cut**, **Trench**, **Craters** (see below).
4. Roads: **Roads > Load roads from OpenStreetMap**, or by hand with **Draw road** and **Edit road** (see below).
5. Fields: **Outline field** (corners, then Enter) or **Paint field**, with single plants or PR's clumps (see below).
   Saving merges each field into one object whose centre lies on a terrain grid vertex.
6. Plants: **Trees (overgrowth)** and **Grass (undergrowth)** (see below).
7. Objects: buildings, fences, rocks, smoke and fire (see below).
8. Gameplay: flags, vehicle and player spawners, combat areas and factions (see below).
9. Sounds, and finally sky, fog and minimap (see below).
10. **Shadows** (Shift+F8) show how the light will fall, without baking. **Profiler** (Ctrl+P) shows what costs the most frames.
11. **Check map** on the top bar (Ctrl+K): hanging and buried objects, buildings on roads, flag errors, missing sounds.
12. **Ctrl+S** saves the map and compiles it for the game (see below). The shadows in the game are made in **Finish > Bake shadows** (see below).
13. **Finish > Pack for players** makes the archives of the finished map (see below).

Controls are described in the program under F12.

### Flying and keys

- **View > Field of view** sets the angle of the flying camera and of the soldier separately. The game shows a soldier 63° from bottom to top.
- W A S D and Q E fly, the right mouse button turns the view. **The wheel sets how fast you fly**, and the program remembers it.
  Shift + wheel still changes the brush size. When it is set very slow, the speed shows on the map while you fly.
- The keys also work after a click in the panel on the right, except while you type in a text field, and with keyboards of other alphabets.
- **Help > Change keys** sets every key: flying, walking as a soldier, rotating objects, the menu and any tool. Double-click a row and press the
  new key. If something else used it, the window says what has lost its key. Esc, Enter, Backspace, Delete and copying stay as they are.

## Window layout

- **Left**: sections in the order of work: terrain, ground, roads, fields, plants, objects, moving, gameplay, sounds, finish.
  Keys 1–9 and 0 switch sections.
- **Right**: tools of the chosen section and settings of the chosen tool. Less common ones are folded under headings with an arrow,
  and the program remembers which you unfold. “on” means that a folded condition is active.
- **“Whole map”** at the bottom of the panel holds commands for the entire map, e.g. roads from OpenStreetMap. They are in the Map menu too.
- **Top**: save (orange when there are unsaved changes), undo, view switches, map check and minimap.
- **Ctrl+F** finds a tool by name or word, e.g. “elevator”, “forest”, “spawn”.
- **Finish** leads you step by step through completing the map, from the sky and shadows to the archives for players.

## Saving and compiling

- **Ctrl+S** saves what has changed and compiles the files that depend on it. **File > Compile when saving** turns the second part off.
- **Save selected parts** (Ctrl+Shift+S) saves only what you tick: terrain, terrain textures, roads, fields, overgrowth, undergrowth, objects,
  moving objects, gameplay, sky or sounds. The rest stays unsaved in the program.
- **Ground > Compile them on every save** can be turned off while you paint. Saving is then faster, and the ground textures are compiled
  when you go to another section, leave the map or press **Save and compile them now**. Until then the game shows the old ground.
- **Compile map** (Ctrl+B) compiles everything again. A 2 km map takes about 15 seconds.

| Compiled here | Files |
|---|---|
| Terrain | `terraindata.raw` |
| Terrain textures | `Colormaps`, `Detailmaps`, `LowDetailmaps`, `lowdetailtexture.dds`, `groundhemi.dds` |
| Overgrowth atlas and collisions | `Overgrowth/OvergrowthAtlas*`, `OvergrowthCollision.con` |
| Undergrowth atlas | `Undergrowth.dat`, `UndergrowthAtlas*` |

The results were compared with files that BF2Editor compiled for PR maps. Lightmaps are baked separately, because it takes longer (see “Baking lightmaps”). If a set uses a grass model that your
BF2Editor does not have, the old undergrowth files stay and the program says which model is missing.

When a map is opened, the program checks whether the files of the game are older than what was painted, for example after saving in a version
that did not compile yet. It then says so, and the next Ctrl+S compiles them.

The game reads a map's own models only from `objects_server.zip` and `objects_client.zip`. Saving a map with fields, own poles or moving
objects made here updates both archives. If the game is running and holds them, the program asks to close it and save again.

## Brush shapes

The brushes for terrain, ground and plants are round, or have the shape of a picture. Choose it under **Shape** in the brush settings.

- **Add brush** reads Photoshop brushes (`.abr`, the format that most brushes on the internet come in) and pictures (`.png`, `.tga`, `.tif`, `.jpg`,
  `.bmp`, `.dds`). In a picture the alpha channel says how strongly each place paints. Without one it is the shade of grey, black on white or
  white on black.
- **Rotation**: fixed, random, or along the stroke. **Separate imprints** prints the shape every so often, as in Photoshop. Without it the
  brush works all the time while the button is held.
- Added files are copied to the `brushes` folder, which updates never touch. Delete a file there to remove its brushes.
- From `.abr` files the program takes the shape, name and spacing, but not dual brushes, textures or scattering. Round brushes described only by
  numbers are left out, because the program has its own.
- The terrain grid is usually 2 m, so a small brush with fine detail shows on the ground colour, not in the relief.

## Detail

A map has 6 detail layers, and colour and detail are separate things. Colour is seen from afar, detail up close.
**Paint detail** has three modes: detail and colour, detail only, colour only.

- The colour comes **from a texture** or **from the palette**. The palette is shared with the **Paint colour** tool.
  **Add to palette** stores the current colour and a right click on a colour removes it. The palette is kept after closing.
- Ctrl + click picks the detail under the cursor, and also the colour when it comes from the palette.
- A slope or height condition limits the brush, e.g. rock only on slopes above 25°.
  The button under the conditions applies the layer to the whole map at once.
- **Slots 1–6**: each layer is a pair of a **detail texture** (the pattern seen up close) and a **colour texture** (what it paints with and what you see from
  afar). You choose both from lists with pictures; below them are the detail, the colour, and both together as the game mixes them.
  The guides of DICE and Forgotten Hope 2 advise this order: 1 rock, 2 grass, 3 sand or dirt, 4 tarmac, 5 and 6 anything.
- Another detail texture changes the slot on the whole map at once. With **Set the rest as on PR maps** the slot also gets the colour, in-game surface, size
  and look from afar that PR maps use most often with it. Ctrl+Z does not undo this. Ground that is already painted keeps its colour.
- **More settings of this slot**: size of one texture, in-game surface, look from afar, and laying the texture on slopes from the side (for rock).
- The lists also have the textures a map brings itself, in `common/terrain/textures` or `Editor/common/terrain/textures`.
- **Show on the map** under the list of layers (Shift+F3) colours the ground by detail layer, so you see which detail lies where. It is off
  until you turn it on and works with every tool. The slider sets how see-through the colours are, **Colour** changes the colour of the
  selected layer: at first red, green, yellow, blue, purple and cyan from the top of the list. The surroundings show their type of ground in the
  colour of the first layer of that type. None of this is saved to the map.
- F1 shows colour with detail, F2 colour alone, F3 the layer layout.

## Overlay pictures

**Ground > Overlay pictures…** lays up to three pictures over the terrain, e.g. an old map, an aerial photo from the war or a sketch. The window can stay open
while you work, and the tools draw on the terrain under the picture.

- **Align by two points**: click a spot on the picture, then where it belongs on the map, and the same for a second spot far away.
  The picture is moved, turned and scaled to fit. You can also type the width, position and rotation, or drag it with **Move with the mouse**.
- Opacity is set for each picture. **Shift+F2** hides and shows them all.
- The pictures are copied to `Editor/tmp` of the map, their settings are in `Editor/bf2pme_overlays.json`. The game, the minimap and the packed map never have them.
- A **new map from a real place** keeps its imagery there as a backup, as it was downloaded: `satellite.jpg` and `satellite_surroundings.jpg`.
  The first one is ready as overlay 1, turned off.

## Heightmap resolution

The PR team plans heightmaps with one point every metre: 1025 × 1025 on 1 km, 2049 × 2049 on 2 km and 4097 × 4097 on 4 km.
New maps are made this way, and older ones can be upgraded in **Terrain > Heightmap resolution**.

- **Upgrade**: *Smooth between the old points* makes round hills, *Exactly the same shape* only divides the old faces. The old points keep
  their heights either way. Nothing is written until you save, and the previous files go to the backups.
- **Two heightmaps**: the present game can draw at most 1025 × 1025 points, so on 2 and 4 km maps the editor keeps both:

| Files | What they are |
|---|---|
| `HeightmapPrimary.raw`, `HeightmapPrimary.mat`, `Heightdata.con` | 1 m grid. The editor reads it first |
| `HeightmapSecondary_*.raw` | the eight tiles of the surroundings, also 1 m and as many points as the map, 16 bits per height instead of 8 |
| `legacy/HeightmapPrimary.raw`, `.mat`, `legacy/Heightdata.con` | the old grid, read when the first one is missing. Written anew with every save of the terrain |
| `legacy/HeightmapSecondary_*.raw` | the old surroundings: 257 × 257 points of 8 bits in each tile |

- **Which one the game reads**: `Init.con` runs `legacy/Heightdata.con`, so the map still works in the present PR. For a game that can read the
  1 m grid turn on **The game reads the 1 m heightmap** in the same window.
- **This layout is a proposal.** The PR team has not published names for the new files. If the engine decides on others, only `bf2map/highres.py` changes.
- **In the present game** ditches and trenches narrower than the old grid (2 m on 2 km maps, 4 m on 4 km) look coarser than in the editor. The compiled
  terrain, baked shadows, roads, fields and tree collisions are made for the old grid.
- **BF2Editor** has not been tried with these maps. If it saves an old heightmap over the 1 m one, the program says so when you open the map; look for the 1 m
  version in the backups.
- **Surroundings**: an upgrade keeps their old points and fills in between. At the edge of the map they come up or down to it over the last 4–16 m.
  A new map from a real place takes them from data with a point every 2–8 m, filled in to 1 m. A map upgraded in version 2.11.0 has fine ground in old surroundings:
  open **Heightmap resolution** again to upgrade them too.
- **Size**: the surroundings of a 2 km map take 67 MB on the disk and those of a 4 km map 270 MB. The program needs about 1.5 GB of memory for a 2 km map, 3 GB for 4 km.
- Maps larger than 4 km keep their grid.

## Surroundings (surrounding terrain)

The eight tiles around the playable area are shaped and painted with the same tools as the map.

- **Raise / lower, Smooth, Flatten, Roughen, Even ramp, Paint detail** and **Paint colour** work across the edge of the map. Turn it off with
  **Affect surrounding terrain** under the brush. On old maps their points lie 8–16 m apart, so a small brush grows there to reach them, as its ring shows. The surroundings always take the height of the map at its edge, so no gap opens.
- **Ground > Apply an image to the surroundings** gives them their own colour: a picture of the whole area with the map in the middle, or a texture that
  repeats every so many metres. A preview shows the result, the colours of the map can fade into it, and Ctrl+Z takes it back. One pixel covers 4 m on
  a 2 km map. **Apply an image as ground colour** still changes only the map itself.
- **View > Surrounding terrain** (Shift+F6) hides them. They stay in the map.
- **Names of the tiles**: with the grid (G) each yellow square has its name in the north-western corner, e.g. `tx05x02` on the map and `tx_s2` around it.
  The files in `Colormaps`, `Detailmaps` (with `_1` and `_2` added) and `Lightmaps` have the same names. The line at the bottom shows the tile under the cursor.
- **Terrain > Smooth the surroundings** and **Fit the surroundings to the map edges** work on all of them at once.
- **Ground > Only in chosen places > Apply to the surroundings** paints them by slope or height, e.g. rock on steep slopes.
- The game draws no detail textures there. A painted layer leaves its colour and its **Seen from afar** type: smooth, slightly bumpy or rocky.
  F3 shows the types in the colours of the layers. The type is a setting of the layer, under **More settings of this slot**.
- In the present game the surroundings are coarse: on a 2 km map one grid square is 8 m, one pixel of colour 4 m and one step of height usually below 1 m.

### Low detail texture

From afar, and everywhere in the surroundings, the game multiplies the colour by one texture, `lowdetailtexture.dds`. It is made of three
grey pictures, one in each colour channel. **Ground > Low detail texture** puts it together from detail textures:

- **Flat ground** (blue): for “slightly bumpy” layers such as grass, sand and dirt. Two textures can be mixed, e.g. 60% grass and 40% gravel.
- **Rock seen from above** (red) and **Rock on slopes** (green): for “rocky” layers.
- **Keep the brightness of the ground** evens out the texture, so that the ground does not get darker or lighter from afar.
- **Repeats** set the size (far tiling). A smaller number hides the repeating pattern from the air.

The 3D view shows the result. The minimap does not use this texture.

## Roads

- **Draw road**: click points, Enter finishes. The ends snap to other roads.
- A new road does not change the ground. It lies on the terrain as it is, until you confirm it.
- **Edit road**: click a road, then one of its points, and pull the arrows, also up and down, or type the height.
  The road shows in the air at once. **On the ground** puts a point back, **Even slope** makes the whole road climb evenly.
  Ctrl + click adds or removes a point. Delete removes the selected point, or the whole road when none is selected.
- **Fewer points** takes away the points that the shape of the road does not need, e.g. after importing. The road moves by less than half a metre.
- **Enter** or **Fit the terrain to this road** confirms: the ground rises or falls to the road, gets painted, and plants disappear from
  it. What happens is set in **Junctions and ground under the road**. There you can also turn on changing the ground as soon as a road is drawn.
- A road that waits for confirming is marked “terrain not fitted”. Saved like that, it lies on the old terrain in the game.
- The list of road types shows their textures, with a large preview next to the highlighted one.
- The width comes from the road type, as in BF2Editor. A road ends at the map edge.
- After terrain changes, saving refits the meshes of roads whose ground has moved.

### Junctions

- A junction is a separate mesh of the same kind as a compiled road: a smooth surface without lane markings, rounded corners
  and kerbs following the curve. The roads under it are cut out, so nothing should flicker or overlap.
- They appear by themselves when you draw a road or import from OpenStreetMap. On an existing map use **Roads > Make missing junctions**.
- **Junction** tool: a click creates or selects one. The corner radius and surface can be changed, Delete removes it.
- A dirt track meeting asphalt gets no junction. It simply fades out at the edge.
- A red point marks a place where the roads no longer meet or there is too little room.
- BF2Editor does not show these junctions, and when saving it may remove `run Junctions.con` from `Init.con`.
  Open the map here afterwards: the program notices this and puts the entry back when you save.
- **Corner radius** is meant for a right angle. In a sharp fork the point between the roads is rounded more tightly, like a real kerb.
- **Lightmaps**: junctions take no part in making them, neither here, in BF2Editor nor in the BF2 add-on for Blender, so they leave no black patches.
  BF2Editor does not load them, because `Junctions.con` stands only in the part of `Init.con` for the game. If the entry ever gets into the part
  for BF2Editor, the program warns you and saving moves it back.
- Saving rebuilds the meshes made by older versions of the program, and says so when the map is opened.

### Roads from OpenStreetMap

- A new map from a real place offers to load the roads. On another map enter the coordinates of its centre:
  and, if the map is not 1:1 or is turned, the same scale and rotation. The program remembers them for maps made here.
- Every kind (main, local, streets, cobbled, gravel, dirt, driveways, paths) gets a PR road type of your choice.
- Bridges longer than 12 m and tunnels are skipped. Red circles show where a bridge object is needed.
- Loaded roads are named `osm_...` and are edited like any other. Importing again replaces them
  but leaves roads drawn by hand. Ctrl+Z undoes the whole import.
- The largest PR map has 383 roads, so in a town turn off the less important kinds.

## Fields

- **Single plants**: two crossed pictures cut out of PR's clumps. They follow the edge of a field to a metre or two. You set the spacing, and
  they can stand **in rows** in any direction. Corn and cannabis need about a third of the vertices of clumps, wheat and the like about the same number.
- **PR clumps**: the ready bunches, about 9.5 m wide, which were made for placing by hand in BF2Editor.
- A click on a field in the list brings back its settings. Change them and press **Apply to the selected field** to plant it again inside the same outline.
  **Change all clumps to single plants** does it for every field of clumps. Ctrl+Z takes both back.
- Either way a field is one object in the game.

## Trenches and craters

- **Sharp cut** digs a ditch of constant depth. Further passes do not deepen it. Ctrl builds a bank.
- **Trench**: click a line, Enter digs. Pattern: zigzag, crenellated or straight, with a bank and gentle exits at the ends.
- **Craters**: a click or drag scatters craters of random size that do not overlap.
- Trenches and craters paint the soil and remove plants there. Both can be turned off.
- Sharpness is limited by the terrain grid: a slope takes at least one cell, 2 m on most maps, 4 m on 4 km maps.

## Trees and grass

- A set is a group of plants under one number, like a material in BF2Editor. Ready sets can be added from other PR maps,
  and **Edit plants** changes models, density and spacing. A map holds 15 sets.
- **Grid** and **Texture** of grass are chosen from lists with pictures of the finished plant. They hold everything BF2Editor has, and textures
  that only this map has. A new grid brings the texture PR maps use with it most often, unless yours is already used with it somewhere.
- Every set shows pictures of its plants with their height. They also appear in the window with sets from other maps, in the plant table and in the model list.
- The brush avoids roads, junctions and fields. **Only in chosen places** limits it to a slope, a height or one detail layer,
  and the button under the conditions fills all such places on the map at once. Low hardness gives a scattered forest edge.
- **Even density, no empty spots**: the game divides the map into squares of about 200 m and tries random points in each, so a small
  or narrow wood gets only a part of its trees, sometimes none. Grass clumps are rounded down, so rare plants disappear. Turned on,
  the saved files make up for it: small woods get a few cells of a denser copy of their set (`<name>_fill`, visible only in BF2Editor),
  and grass gets a density that gives the number you set. New maps start with it, on older ones tick it once and save.
  It cannot help where the plants need more room than they have: there lower the distance between them.
- Holes between grass clumps usually come from `Variation` 1, which most PR maps use. 0.5 spreads the clumps evenly.
- The colour on the terrain shows which set is where. Trees in the preview (F6) stand exactly where they are compiled for the game.

Leaves, bushes, hedges and camouflage nets are transparent in the preview, as in the game (`RaShaderLeaf.fx`). The program recognises them
this way: the model is in `objects/vegitation` and the material uses the `Base` technique. The same texture in another folder will be opaque.

### 3D grass (F9)

Within `ViewDistance` from `Undergrowth.cfg` you see real clumps: BF2Editor meshes, textures from the map atlas, and colour taken from
the terrain as in `Undergrowth.fx`. They stand where the game puts them:
`bf2map/grass.py` repeats its recipe. `Density` is the number of clumps per square metre.

### Sway in the wind (Shift+F9)

- **Grass** moves as in `Undergrowth.fx`. **Plants > Sway in the wind** sets `SwayScale` of the whole map, and the **Sway** column in
  **Edit plants** sets `TypeSwayScale` of one plant. 0 keeps it still. The strength follows the shader, the speed is a guess, because the engine
  computes it.
- **Bushes and trees placed as objects** move as in `RaShaderLeaf.fx`. Maps have no setting for them.
- **Overgrowth** stands still in the game: that part of the shader is switched off for it. **Move overgrowth trees too** shows it moving in the
  preview only.
- The preview moves plants as PR does. **View > Gusts of wind (experimental)** shows waves travelling over grass, crops and trees in the direction of the
  map's wind instead. The game does not look like that, because its shaders do not know where a plant stands.
- The preview then redraws about 30 times a second. **View > Sway in the wind** turns that off, and it also stops when another program is in front.

## Walking as a soldier (C)

The soldier stands where the centre of the view points. WASD and mouse, Shift sprint, Space jump or stand up, Ctrl crouch, Z prone, Esc ends.

- Eye height from the PR files: 1.47 m standing, 0.95 m crouching, 0.37 m prone. Speeds: run 3.9, sprint 7, crouch 2, crawl 0.8 m/s.
- Collisions use the soldier meshes (`.collisionmesh`, layer 2), tree trunks included. Gaps and jump height follow the PR size guide.
- Approximate: acceleration and the steepest slope on objects (60° for every material). There is no stamina.
- Moving gates and elevators do not start.

Code: `bf2map/walk.py`.

## Objects

- **Select / move**: click or drag a box; dragging moves objects and follows the terrain height.
- **Gizmo**: arrows move (Ctrl+1), rings rotate (Ctrl+2), the yellow square moves horizontally. With Ctrl an arrow makes a copy.
  “Object axes” turns the arrows along its walls.
- **Double-click** an object for a window with exact values. With several selected it moves and rotates them together.
- **Own pivot** (Ctrl+5): click any place, e.g. a corner of a house or a hinge, and the selected objects move and rotate around it. Near a corner
  of a model it snaps to it. It lasts until you select something else, or press Ctrl+5 again.
- **Replace** (Ctrl+H): swaps the selected objects, or all of one kind on the map, for the object chosen from the library. Position,
  rotation, game mode and, if you want, the height above the ground stay.
- **Snapping**: to a grid (Ctrl+3, with a chosen step and angle, including the terrain grid and half of it) and to corners, sides and tops of
  neighbouring objects (Ctrl+4). It also works when placing new ones.
- **Rotating while placing**: drag with the middle mouse button, and click it to change the axis (yaw, pitch, roll). Shift + middle
  button then pans the view, Esc resets the rotation. With **Ctrl** the rotation jumps by 45° from the current angle, also in the gizmo
  and with Shift + wheel.
- **Copying**: Ctrl+C, Ctrl+X and Ctrl+V, also between maps and two editor windows. Objects land under the cursor. The clipboard holds
  plain `.con` text, so you can paste a piece of `StaticObjects.con` too.
- **Transform**: Ctrl+Shift+C copies the position and rotation of an object, Ctrl+Shift+V gives them to the selected ones. Under
  “More for the selected” you can paste only the position or only the rotation.
- **Place object**: models from all of PR. The library has a search box, the **folders** of the mod as on the disk (e.g. `water`,
  `staticobjects › pr`), and two looks: a list of names or a **grid of pictures** in 2 or 3 columns, depending on the width of the panel.
- **Row of objects**: fences, walls, poles. **Scatter with brush**: random rocks and rubble. **Insert group**: a saved set of objects.
- **Objects > Place buildings from OpenStreetMap**: houses of similar size in their real places. Untick models you do not want.
- **Fence**: whole and broken pieces, posts and gates along a drawn line (see below).
- **Trench from objects**: ready-made trench modules laid along a drawn line (see below).
- **Railway track** and **Add to track**: tracks, turnouts, crossings and platforms (see below).
- **Power line** and **Pipeline**: poles with cables and pipes laid along a drawn line (see below).
- Objects stand on the ground with the anchor point of the model (`anchor` + `anchorOffset`), as in BF2Editor. The height above ground
  is measured from it.
- F7 shows and hides objects. Smoke and fire are in the category “Effects (smoke, fire…)”.

### Objects of one game mode

By default every object stands in all modes. **Object layer** at the top of the Objects section changes that, e.g. for the bases of another
faction in AAS Alt.

1. **Add for a mode** and choose the mode and size. New objects go to that layer until you choose another one.
2. Objects of the other layers are hidden meanwhile, so you cannot move them by accident.
3. **Move selected here** moves existing objects to the chosen layer.

The objects are saved to a separate file, e.g. `StaticObjects_aas32.con`, which `Init_aas32.con` loads only in this mode. That is how PR maps
do it (`Factions/setLayerMode.tweak`). A layer can add objects, but it cannot remove those that stand in all modes.
Baking gives such objects their own lightmaps. They throw shadows only on objects of the same layer, because the terrain is shared by all modes.

### Smoke and fire

`ambStat_…` effects are animated in the 3D view: smoke, fire, mist, dust, snow and water. The program reads the particle emitters from the
mod files and computes them like `Particles.fx`. View > Smoke and fire (Shift+F7) turns them off. Colours and sizes are approximate, and
water sheets in waterfalls (mesh particles) and lights are not shown. Their sounds are in the Sounds section. Code: `bf2map/effects.py`.

### Fence

Click the route, Enter places. There are 36 kinds from the PR folders: wooden, plank, wire mesh and corrugated fences, concrete and brick walls,
barriers, hesco and others.

- Pieces reach from one joint to the next, so no gaps open on slopes and corners. Posts stand where the pieces have none of their own.
- **Broken** and **Missing** set how much of the length is damaged or empty, **Unevenness** how much the pieces lean and stray. **Shuffle** (R) tries
  another arrangement.
- **Ctrl + click** leaves an opening, with posts and a gate if the fence has them. **Leave roads free** makes gaps at roads.
- Models cannot be stretched, so a corner may move by up to half of the shortest piece. The preview shows it before placing.
- Long pieces are used only on straight ground. **Longest piece** limits them everywhere.
- The lengths come from the models and from how the pieces follow one another on finished PR maps.

### Power line

- Click the corners, Enter places poles and cables. Green points are the insulators the cable ends will reach.
- A cable model cannot be stretched, so poles stand at distances for which a cable exists. A corner may therefore move by a few metres.
- A click near an existing pole connects the line to it. If no cable fits, a pole without other cables can be moved closer.
- On straight sections one triple model replaces three cables. `powerline` gets `cable100m_powerline` bundles, so its spacing is always 100 m.
- Mounts of the PR poles were checked against PR maps. In other poles the program looks for insulators in the mesh. Code: `bf2map/wires.py`.

### Pipeline

- Three kinds: thin `wpipe_…`, large `pipeline_…` and ventilation `vent_pipe_…`. Click the corners, Enter places.
- Only turns that have a bend piece are possible: 90°, and also 45° for the large pipeline. Section lengths depend on the pieces too.
- The pipe follows the terrain and bends slightly at the joints. Supports are placed where they reach the ground.
- Start at a green point, the open end of an existing pipe, to extend it. Code: `bf2map/pipes.py`.

### Railway track

There are two sets with the same ends, so they can be joined:

- **izmash_pack** (single or double) needs its `railway` folder in `objects/staticobjects/izmash_pack` of the mod, and `railway_01_*.dds` in its `textures` folder.
- **From the game**: `train_rail_24`, `48`, `96` and the bends of 10° and 20° from `industry/ind_objects`, which are in the mod already. There are no
  shorter pieces, buffer stops or signals, so the track keeps to your line less closely. **Add to track** has its crossings (`train_rail_crossing…`) and
  the **Y turnout** (`trail_rail_shift`), which goes to a free end, because it splits evenly to both sides.

- Click the route, Enter lays the track. Curves of 150, 70 or 40 m. The modules bend only by fixed angles, so a corner may
  pass a few metres away from your point; the yellow outline shows it before you lay anything.
- The gradient is limited (2.5 % by default). The terrain gets embankments and cuttings under the track, Ctrl+Z takes back both.
- **Start** and **End**: a buffer stop, a track that sinks into the ground, or an open end. Open ends are green points. Start at one to continue
  the track or to lead a branch. A double track started at a single one, or the other way round, begins with the right switch.
- Distance stones and signals can stand along the track by themselves.
- **Add to track**: point at a straight and click to put in a turnout, a road, farm or footpath crossing, or a platform. R turns it round.
- Two ends rarely meet by themselves, because the angles are fixed. Code: `bf2map/tracks.py`, `bf2map/ui_tracks.py`.

### Trench from objects

**Set** chooses the models:

| Set | Models | Usual width and depth |
|---|---|---|
| izmash_pack modules | whole trench sections from `objects/staticobjects/izmash_pack` (folders `trenches` and `textures`) | fixed |
| PR trenches | `pr/trench`: `trench_15m`, `5m`, `corner`, `end`, light (`_v1`) or dark (`_v2`) earth | 3 m, 1.15 m |
| Ason's trenches | `ason_test/trenches_v2`: `ason_trench_10m`, `5m`, corners, bunker | 1.5 m, 0.9 m |
| Ukrainian trenches | `ukraine_trench_4m`, `ukraine_mg_nest_sandbags` | 2 m, 1.2 m |

The last three are single walls with a bank behind them. The program stands them in two rows facing each other and digs the floor in between.
Widths and depths come from how PR maps use these models; both can be changed.

- **Rounded bends** or **Angular bends**. In an angular layout right angles (± 12°) get the set's corner pieces, other sharp turns a wall across
  the corner. The Ukrainian set has no corner piece.
- **Start** and **End**: ramp down, dead end, open, and a bunker (Ason) or an MG nest (Ukrainian).
- These sets make no junctions. To join two trenches delete the walls that stand in the way.
- The earth of the models has its own colour, so pick a similar detail texture under **More about the terrain**.

#### Own sets

**Own sets…** under the list makes a set from any models of the mod.

1. Choose **New**, give it a name and say what the models are: single walls (one row on each side of the line) or whole sections with the floor and both banks.
2. **Add model…** picks from the library. Add straight pieces of different lengths, because short ones are used in bends. A corner (walls only), a dead end
   and a nest are optional.
3. The program measures each model: where its front is, how long it is and where the ground was. Look at the picture from the side: the green line should
   lie on the ground around the trench, the blue one on the boards. Correct the numbers if not; **Turn by 90°** helps when the front was not recognised.
4. After **Save** the set is on the list like the others.

The sets are kept in `settings.json`. Own sets make no junctions. The ground level is a guess when the bank goes far down into the earth.

For all sets:

- Click point after point, Enter places. A yellow outline shows the modules before anything changes. Ctrl+Z undoes objects and terrain together.
- The ground under the floor goes down and at the sides it climbs onto the bank, so there are no gaps under the trench. **Slope width** is
  the distance over which the terrain returns to its old height.
- izmash_pack only: a line that starts or ends on an existing trench makes a branch (T), and a second one at the same place a crossing (X). A line from an open
  end continues the trench. If both ends touch a trench, only the start is connected.
- izmash_pack only: **Enemy** is the side that firing bays and sandbags face.
- Works best on a 1–2 m terrain grid. On 4 m (4 km maps) the dug area can be wider than the bank.
- After changing the models refresh the data: `python -m bf2map.trench_data <trenches folder> <okopy_src folder>`
  for izmash_pack, `python -m bf2map.trench_walls <mod>/objects/staticobjects` for the other sets. Code: `bf2map/trenches.py`, `bf2map/trench_walls.py`, `bf2map/trench_own.py`.

## Gameplay

- First choose the mode and size, e.g. AAS Std (64). A new mode can be copied from another one.
- **Step** is the flag order from the team 1 side, **Route** is one of the randomly picked routes, **Pick** is how many flags are chosen
  in a step. Together they form the `supplyGroupId` from the AASv4 guide. Coloured lines show the routes.
- **Vehicle spawner** and **Player spawn** place a spawner with a click, dragging sets its direction. It belongs to the nearest flag or to the one
  chosen under “Belongs to”.
- **Double-click** a flag, spawner or spawn point for all its settings, as in BF2Editor: vehicles of both teams, respawn and abandon times,
  number of vehicles, spawn group, bots only, parachute, capture time, flag value and so on. Other lines of the template can be edited as text.
- **Combat area**: click the corners, Enter finishes. It can be a map border or a no-entry area, for everyone or one team, on foot or in
  chosen vehicles. **Whole map as border** makes the border at once. The time to come back is shared by the whole map.
- **Parachute drop**: click where the planes appear and where they end. Set the team, the number of planes, one every how many seconds and the
  height. It is a vehicle spawner of the PR object `paradrop` with `paradrop` in its name, which is how the PR
  script recognises it. The whole flight has to stay over the map.
- **Fix names and settings** under the check corrects the chosen mode as the PR guides describe: flag names `cpname_<map>_<mode><size>_…`, spawn
  points that work next to vehicles, and vehicles that would disappear when left alone.
- **AASv4 check** shows gaps in the order, missing bases, unequal routes and similar errors.
- **Factions and tickets** changes `Init.con`: factions, tickets, ticket loss and view distance. The chosen mode can have its own factions
  and tickets.
- Factions have the names players see in PR, with the PR code in brackets. The codes differ from BF2: `us` is the Marine Corps, `usa` the Army.
- Vehicles are shown as they look from outside (geom 1, LOD 0), with turrets, wheels, guns and rotors in place.
- In mode files edited by hand, e.g. CO-OP, only what you change is modified. Unusual files are left alone and you are told so.
- Flag names shown in the game have to be added to the PR localisation files.

## Sky, fog and water

**Finish > Sky, sun, fog and water**. All settings can be taken from another PR map. F8 turns on the in-game sky, light and fog
outside this window too. After changing the sun bake the lightmaps again.

- **Water** is drawn as in the game: the colour of the map, a reflection from the environment map and waves. The deeper, the less of the bottom
  is seen. The game takes the depth from the lightmaps, so a water plane added after baking may be invisible there. **Check map** lists such
  planes and **Finish > Bake shadows** corrects them. Code: `bf2map/water.py`.
- **Sun where I look** puts the sun at the cross in the middle of the 3D view. The right mouse button turns the view.
  **Show the sun** turns the view towards it.
- The yellow circle is the sun that the light comes from. It should cover the sun painted on the sky. After changing the sky rotation
  or texture, set the sun again.
- **View distance** (`GameLogic.MaximumLevelViewDistance` in `Init.con`) stands above the fog, and a line below warns when the fog ends behind
  it. The same value is in **Factions and tickets**. A mode with its own file, e.g. `Init_night.con`, can have another distance, which this
  window does not change. Taking the settings of another map takes its view distance too.
- The lists of skies and clouds have pictures, with a big one next to the list. Clouds are shown on blue.
- **Texture suffix** (`customTextureSuffix` in `Init.con`): with `woodland` the game takes `x_woodland.dds` instead of `x.dds` wherever the mod
  has such a file. The list has the suffixes used on PR maps, with the number of textures under it, and you can type another one. Objects,
  vehicles, roads and effects in the 3D view change at once. Lines with a suffix for a single mode stay as they are.
- The sky is mapped as in `SkyDome.fx` and on the dome mesh of the game. Clouds do not move in the preview.
- **Wind set on this map** writes `windManager.globalWindSpeed` and `globalWindDirection` to `tmp.con`, as a few PR maps do. It also steers the
  gusts in the preview. What it moves in the game has not been checked. It is not the grass.

### Shadows (Shift+F8)

- A preview of what the lightmaps will look like, counted live on the graphics card in the same way as baking does it, and with the light formulas of the
  PR shaders. The sun throws shadows whose edges get softer the further away the thing that throws them. The sky lights a place the less, the less of it
  can be seen from there, so it is darker beside walls, under roofs and in forests. After a change the light of the sky settles within half a second.
- On Fading Reach the brightness of a pixel differs from the view with baked lightmaps by 1–2 % on average. Beyond about 700 m and in small gaps it differs more.
- **View > Soft light of the sky with them** turns the second part off, for slow graphics cards.
- Crops throw no shadows, only receive them. The same holds for baking, here and in BF2Editor or Blender.
- Leaves are not shaded, as in the game. Lamps show only after baking.
- Nothing is saved: the game uses lightmaps, which are baked separately.

### Baking lightmaps

**Finish > Bake shadows** counts the shadows for the game on the graphics card. Do it when terrain, buildings, trees and the sun are ready.

1. Choose what to bake and press **Bake**. You can go on working meanwhile, or press **Stop**. A 2 km map with 9000 objects takes about 1 to 3
   minutes on a Radeon RX 6800. A slower card needs more time; start with **Quick look**.
2. The result appears in the 3D view at once. **View > Baked lightmaps** (Ctrl+F8) turns it on and off, also for the lightmaps already in the map.
3. If it looks right, press **Save into the map**. Only then do the files change. The old ones go to the backups.

| File | Contents |
|---|---|
| `Lightmaps/tx##x##.dds` | terrain: green the sun, blue the sky, red the depth of water |
| `Lightmaps/Objects/LightmapAtlas*.dds` | objects: green the sun, blue the sky, red lamps |
| `Editor/Lightmaps/tx_s*.dds` | the surroundings: sun and sky |
| `Lightmaps/Objects/LightmapAtlas.tai` | where the lightmap of each object lies in the atlases |

All pictures are DXT1 with mipmaps. Every version of a model for further away gets its own lightmap, and so do wrecks.

- **One tile of terrain**: automatic gives two pixels a metre, as in Rhino's guide “Advanced 3DsMax Lightmapping” from the PR forum. Tiles of plain sea
  are saved as 8 × 8 pixels.
- **Size for objects**: automatic starts from the sizes set in the models (`.samples`) and makes small things smaller, until all fit in 40 atlases.
- **Light in closed places** brightens interiors. **Strength of the sun** above 1 suits very sunny maps. **Water is clear down to** sets how deep the bottom is seen.
- Shadows are thrown by terrain, objects and overgrowth, and light passes between leaves. Crops, roads and junctions throw none.
- **Surroundings** get the sun and the sky too. The game shows them in `Colormaps/tx_s*.dds`, which saving compiles again.
- **Lamps**: objects with a light source light up what stands around them, with shadows. PR has 32 made for this in
  `staticobjects/pr/LightSources`, and many of its lamp posts and bulbs have one too. All lamps on a map share one colour, **Baked lamps on objects**
  in the sky window. If it is black, as on many maps, their light does not show, and the baking window says so.
- **Lamps light the ground too** is off, because the maps of PR do not do that.
- Baking runs in a separate process, so a failure of the graphics driver there does not close the editor.
- Compared with the lightmaps BF2Editor made for `muttrah_city_2`: names, places and rotation agree, the correlation of sunlight is 0.97 on the terrain and
  0.90 for a typical object. The light of the sky differs more, because every map had its own settings. Light of lamps: 0.91 on `kozelsk`, 0.85 on
  `fools_road`, 0.73 on `vadso_city`. Sun on the surroundings: 0.94 on `muttrah_city_2`, 0.87 on `dovre`. It has not been checked in the game.

## Reflections (environment maps)

**Finish > Reflections**. Windows, vehicles and water reflect the nearest environment map.

- **Place** puts `DefaultEnvMap` objects evenly over the map, one every given number of metres and at the given height above ground or water.
  It skips places that already have one nearby and keeps them out of buildings. You can move them later like any object.
- **Generate pictures** makes `Envmaps/EnvMap*.dds` and `EnvironmentMapInfo.emi` from the 3D view, 17 of them in about 4 seconds. The order and
  rotation of the pictures were compared with the ones BF2Editor made. Light and brightness differ slightly.
- Generate them again after moving them or after bigger changes to the map or sky. **Map check** (Ctrl+K) finds the ones without a picture.
- PR maps have at most 134 of them. The program warns when you want more.

## Minimap

**Minimap** on the top bar (Ctrl+M) makes an image in one of two styles:

- **View from above** (the default): a picture of the map made of textures, trees and objects.
- **Topographic map**: green forests, labelled contours, peaks, grey buildings, roads by type, railways, bridges, fields, water.

In PR the A–M / 1–13 grid and scale bar are drawn on the image itself, so the editor draws them too.
The minimap does not refresh by itself. Save it again after bigger changes.

## Profiler (Ctrl+P)

An estimate from the files of what the map asks of the graphics card. It is not a measurement and does not tell the number of frames.

- **Where you stand**: draw calls and triangles in the direction you look, and which objects cause them. It follows the camera.
- **Objects**: every kind with its copies, materials, triangles, LODs, texture memory and collision faces. Double-click goes to a copy.
  Hints point out many materials, missing LODs, textures loaded for one object, and heavy collisions.
- **Textures**: memory by folder. A folder used by one or two objects is a waste, as the PR guide on choosing statics explains.
- **Heavy places**: the map from above, bright where a soldier sees the most draw calls. Click to go there.

Counted: objects, saved fields and vehicles (memory only). Trees of the overgrowth are only listed by number. Not counted: terrain, grass, effects, players, and walls that hide what is behind them.
The distance at which an object disappears is taken from its size and `cullRadiusScale` and is approximate.

## Packing for players

**Finish > Pack for players** saves the map, then makes a folder like the ones in `mods/pr/levels`: `server.zip`, `client.zip`, `Info` and, for
custom content, `objects_server.zip`, `objects_client.zip`, `common_server.zip`, `common_client.zip` with the files that load them.

- The way files are split was compared with all 87 released PR maps.
- The program finds objects that the released PR does not have, with their meshes, collisions, textures and sounds. You can untick them or add
  a folder or a file by hand.
- Notes list what is missing, e.g. lightmaps, the minimap, the loading screen or pictures for the menu.
- The archives are checked after writing. A map with the same name is moved to `backups`, never deleted. The map you edit does not change.

If the game stops while loading the map, start it from the PR launcher with a right click on PLAY > Launch Debugger, in a window. It then names the file or
template it did not find, and the same text is in `mods/<mod>/logs`.

## Moving objects (elevators, gates, barriers)

The **Moving** section, modelled on the elevator and gates of Vadso City. You can also open that map and look at its mechanisms.

1. Place just the gate leaf, barrier or platform in the Objects section, in its closed position.
2. **Make movable** and click the object. The program picks a movement for its shape; change direction, distance, hinge, angle and time in the panel.
3. **Add button** and click a wall, post or the ground. In the game it works with the use key (E).
4. **Space** shows the movement. The blue shadow is the end position.

- **Return**: when pressed again, or by itself after a set time.
- **Several at once**: one button can trigger many things and one thing can have many buttons. “Starts after” delays the start,
  e.g. doors move once the elevator has stopped.
- **Elevator**: the button stays in place and does not travel with the cabin, so put one on every floor. “Platform” means you can stand on it.
- **Hinge**: the engine turns a model around its anchor point. When the hinge is elsewhere, the program saves a copy of the model
  in the map (`objects/staticobjects/moving`).
- **Sounds** from Vadso City are copied to the map when saving.
- Objects made of several parts or without a collision mesh cannot be used. The program tells you why.
- A destroyable object stops being destroyable once it is movable.
- Map check (Ctrl+K) finds things without a button and buttons without a thing.

## Sounds

**Play what is heard here** (M) plays the map around the camera: ambient sounds and the sounds of `ambStat_…` effects such as fire, waterfalls
and rivers. It works while flying, walking and editing. The 16 loudest sounds are mixed in a separate process that exists only while this is on.
The game's fading at the edge of the range is not documented, so it is approximate, and when a sound has several files, the first one is played.

A click adds a sound, dragging sets its range. **Place sounds automatically** lays out forest, water and open ground ambience.
Triggers and birds from `AmbientObjects.con` stay unchanged, but cannot be edited here.

## What the editor saves

- objects: `StaticObjects.con`, of one mode: `StaticObjects_<mode>.con` and `Init_<mode>.con`
- moving objects: `TriggerableTemplates.con`, `Triggerables.con`, `objects/staticobjects/moving/`, `Editor/bf2pme_moving.json`, sounds in `common/sound`
- gameplay: `Editor/GamePlayObjects.con`, `Editor/Layer.con`, `GameModes/*/*/GamePlayObjects.con`, `Info/<map>.desc`, `Init.con`
- lightmaps: `Lightmaps/tx*.dds`, `Lightmaps/Objects/LightmapAtlas*.dds` and `.tai`, `Editor/Lightmaps/tx_s*.dds`, only from the baking window
- reflections: `Envmaps/*.dds`, `Envmaps/EnvironmentMapInfo.emi`
- sky, water and wind: `Sky.con`, `Water.con`, `tmp.con`; view distance and texture suffix: `Init.con`; sounds: `AmbientObjects.con`
- minimap: `Hud/Minimap/*.dds`, `Editor/minimap.dds`
- `HeightmapPrimary.raw/.mat`, `HeightmapSecondary_*.raw`, scales in `Heightdata.con` and `Terrain.con`; with a 1 m grid also the folder `legacy`
- only the changed tiles in `Editor/Colormaps` and `Editor/Detailmaps`; of the surroundings (`tx_s*.dds`) in `Editor/Colormaps` and `Editor/LowDetailmaps`
- low detail texture: `lowdetailtexture.dds`, its size in `Terrain.con` and `Editor/GroundProperties.con`, its recipe in `Editor/bf2pme_low_detail.json`
- roads: `Editor/Splines.con` and `Editor/Roads.con` (for BF2Editor), `Editor/bf2pme_road_heights.json` (points waiting for the terrain), `Roads/*_compiled.mesh` and `CompiledRoads.con` (for the game)
- junctions: `Roads/junction_*_compiled.mesh`, `Junctions.con`, `Editor/bf2pme_junctions.json`
- plants: `Overgrowth/Overgrowth.raw` and `.con`, `Undergrowth.raw` and `.cfg`, `Editor/bf2pme_plants.json`
- detail layers: `Editor/GroundProperties.con`
- `Editor/bf2pme_location.json`: coordinates of the map centre, scale and rotation
- fields: `objects/vegitation/fields/<name>/` (the game draws leaves see-through only in a folder of that name), `Fields.con` and `run Fields.con` in the game part of `Init.con`
- models of fields, poles and moving objects for the game: `objects_server.zip`, `objects_client.zip`
- `Editor/bf2pme_fields.json`: field clumps and plants, so that fields can be edited later
- overlay pictures: `Editor/tmp` and `Editor/bf2pme_overlays.json`, written at once and not with the map
- compiled files: see “Saving and compiling”; `Editor/bf2pme_uncompiled.json` lists what was saved but not compiled yet

The previous version of every overwritten file goes to `backups/<map>/<date>/`.

## Geographic data

The program does not use pictures from Google. A Google Maps link serves only to read the coordinates.

- **Scale** and **rotation**: **Closer** and **Farther** change the scale (1 : 2 fits a place twice as large on the map), the **Rotation** slider turns it by 1°,
  and the preview turns with it.
  **Scale the heights like the map** keeps the slopes as steep as in reality.
- **Terrain** and **Imagery** are chosen separately. **Best for this place** takes the best free source for the place and fills what it lacks from the next one:
  orthophotos of Poland, the USA, Spain, Switzerland, the Netherlands, Czechia and France, elsewhere satellite pictures.
- **Own GeoTIFF file**: heights or a picture; GeoTIFF, or a picture with a world file (`.tfw`, `.pgw`, `.jgw`). In QGIS, a free program for maps, load any layer,
  right-click it, choose Export > Save As, format GeoTIFF, CRS EPSG:4326. UTM, Web Mercator and the Polish coordinate systems are read too.
- **Own map server**: the address of XYZ tiles (`https://…/{z}/{x}/{y}.png`) or of a WMS. Google, Bing and Apple are refused, because their terms
  do not allow downloading. Check the licence of the source yourself and credit it in the map description.

Geoportal (GUGiK), Terrain Tiles (AWS), Sentinel-2 cloudless 2020 by EOX (CC BY-NC-SA 4.0: credit the source, no commercial use).
Satellite imagery outside Poland has approx. 10 m per pixel; in Poland the terrain has a 1 m grid and there is an orthophoto.

Roads and buildings: © OpenStreetMap contributors, ODbL licence (credit the source in the map description).
A query sends only the map bounds to the Overpass server.

## Tests

    .venv\Scripts\python -m pytest tests

The `tests/gui_*.py` files go through the program window. Always give them a copy of a map.

## Licence

The editor code is under the [MIT](LICENSE) licence. It does not cover Battlefield 2 and Project Reality files or map data
(Geoportal, OpenStreetMap and other sources), which have their own terms.

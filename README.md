![](./screenshots/icon1.png)


# Dominus Stellarum

A real-time 4X space strategy game built with Python and pygame. 

Claim a foothold in a procedurally generated spiral galaxy, expand through a network of hyperlanes, and outmanoeuvre rival empires. Build up your fleets, establish gathering points, unleash nuclear strikes, and keep your population loyal—or risk watching your empire fracture from within.

[**Download a release**](https://github.com/hermonochy/Dominus-Stellarum/releases) · [Report a bug](https://github.com/hermonochy/Dominus-Stellarum/issues) · [View the source](https://github.com/hermonochy/Dominus-Stellarum/tree/main/game)

![](./screenshots/screenshot1.png)

## Getting started

### Download a release

The [Releases page](https://github.com/hermonochy/Dominus-Stellarum/releases) contains packaged builds. Download the build for your operating system, and launch the executable.

macOS users will need to run the game from source until a macOS package can be provided for the release.

### Building from source


#### Requirements

- Python 3.10 or newer recommended
- pygame

Clone the repository and enter the project directory:

```bash
git clone https://github.com/hermonochy/Dominus-Stellarum.git
cd Dominus-Stellarum
```

Create and activate a virtual environment:

#### Windows

```powershell
python -m venv .venv
.venv\Scripts\activate
```

#### macOS/Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Install the dependencies:

```bash
pip install -r requirements.txt
```

## Running the game

If you built from source, start the game with:

```bash
python main.py
```

On systems where Python is invoked as `python3`, use:

```bash
python3 main.py
```

## How to play

You begin with a home system and a fleet. Systems under your control produce ships over time. Expand into neutral territory, reinforce vulnerable borders, and attack rival empires. Fleets travel along the hyperlanes shown on the map, so controlling routes and chokepoints is key. The objective is simple: to become the **last empire standing**. Victory is awarded when only one empire remains; AI empires can win too.

#### Controls

| Action | Control |
| --- | --- |
| Select one of your systems | Left mouse button |
| Toggle selection of one or more systems | Ctrl or Shift + click / drag selection box |
| Send a fleet to a system | Right mouse button |
| Pan the view | Drag with middle mouse button / Arrow keys |
| Toggle a gathering point | Click planet with middle mouse button |
| Zoom in / out | Mouse wheel |
| Send X ships from the selected planet | 1–9 |
| Send Y% of the fleet | F1–F10 |
| Toggle nuclear targeting | `N` |
| Pause or resume the simulation | `Space` |
| Increase simulation speed | `+` or `=` |
| Decrease simulation speed | `-` |
| Toggle fullscreen | `F` |
| Exit fullscreen (or quit the game) | `Esc` |
| Start a new game | `R` |
| Save the current game | `Ctrl+S` |
| Load a saved game | Select **Load Game** from the main menu, then choose a save file |

#### Game saves

Press `Ctrl+S` during a game to open the save prompt. The suggested filename is the next unused `saveN.galaxy` name; you can replace it with a custom name. Save files are written to the `saves` folder in the same human-readable text style as custom galaxy files. To resume a game, select **Load Game** from the main menu and choose a `.galaxy` save file. 

#### Achievements

Open **Achievements** in the main menu (or press `H`) to see all 16 achievements, their requirements, and the dates you unlocked them. New achievements appear in the campaign event log. They persist independently of saved campaigns, so restarting or deleting a campaign does not erase an achievement.

#### Fleet orders

1. **Select a system:** Left-click one of your systems.
2. **Choose a destination:** Right-click another system to send a fleet.
3. **Choose the force:** Use the number keys to send a small fixed number of ships, or the function keys to send a percentage of the available fleet.
4. **Plan around the map:** Fleets can only travel along connected hyperlanes.

#### Capital and command ship

Every empire is led by a single command ship. There is no separate capital building: the capital is simply wherever the command ship is docked, and it travels with the ship while the ship is in transit.

Press `L` to select or deselect your command ship. While it is selected, right-click another friendly system connected by hyperlanes to relocate it. The command ship cannot capture systems, and it never draws ships out of your garrisons.

Relocating is not free of risk. While in transit the command ship can be caught in the crossfire of any hostile system or fleet whose guns reach it—and since gun range grows with the size of a garrison, the biggest fleets threaten the widest stretch of space. It repairs itself slowly while docked, but it can be destroyed in three ways:

- Incidental fire while travelling between systems.
- A nuclear strike, if it lies within the blast radius.
- The capture of its current system by an enemy fleet.

Losing a command ship is a serious blow. All new orders are blocked for 180 simulation seconds—no fleet launches, no nuclear strikes, no gathering-point changes—while a successor takes command and establishes a new capital. 

If you lose your command ship, the consequences are permanent. When the disruption ends, the succession completes: your former empire passes to AI control and the game continues without you. You can watch it fight on, but you can no longer issue orders—and if that empire goes on to conquer the galaxy, the game records it as a defeat. You died, and your empire won without you.

The surviving, unlaunched nuclear arsenal is inherited by the empire controlling the system where a command ship is lost, regardless of who caused its destruction. A ship lost in transit leaves its arsenal at the nearest star; if that star is unoccupied, the missiles form a recoverable depot. A strike on a capital that remains under its original owner preserves that owner's stock. If an empire loses its last system before its replacement command ship is established, its remaining stock passes to the final system's new owner. Missiles already launched continue to their targets.

AI empires face the same risk, and their command ships are handled by the same director: an AI capital quietly relocates toward safer systems whenever it is threatened or when a better-defended world lies further behind the lines. Hunting down an enemy capital therefore takes patience, and enemy capitals are not marked on the map.

##### Escorts

You can recruit an escort screen for your command ship. Escorts:

- **Guard the capital** while your flagship is docked and **protect the flagship in transit**, automatically returning fire at any hostile system or fleet engaging it.
- **Soak incoming fire**: With 5 escorts roughly 2-in-3 shots are absorbed; with hundreds, the flagship is nearly untouchable. Absorbed shots attrit the escort count, so screens wear down under sustained fire.
- **Cannot be taken over by the AI** — the escort pool is yours alone (unless you are killed), and works fully under autopilot.

However, having many ships concentrated around the capaital may attract the unwanted precense of a nuke...

#### Gathering points

To avoid manually sending newly generated ships to frontier planets, **Middle-click** any system (yours, neutral, or enemy) to toggle it as a gathering point, marked with an orange reticle. Your systems automatically send newly produced ships to gathering points, choosing the best one based on:

- **Distance** — closer gathering points are preferred.
- **Vulnerability** — thinly defended gathering points receive priority over ones already well stocked.
- **Safe passage** — routes that would cross enemy territory are avoided. If a gathering point cannot be reached without passing through hostile space, your ships stay home rather than fly to their deaths.

Gathering points persist even if the system changes hands — place one deep in enemy space to stage an invasion, or hold a contested chokepoint.

#### Nuclear Warfare

Arm nuclear targeting with N, then right-click a target system to launch. The missile destroys all ships in its blast radius and damages nearby system production. Both launcher and victim suffer citizen morale penalties—use carefully to avoid triggering rebellions. AI launch decisions account for expected enemy damage, friendly collateral, their own losses, and flagship safety. 

#### Diplomacy and Alliances

Every pair of empires has a symmetrical relationship from -100 to +100. Negative values mean hostility, zero is neutrality, positive values mean friendliness, and a formally agreed relationship above +90 represents an alliance. Military and territorial losses cause proportional diplomatic damage. Neutral and friendly empires do not automatically attack each other; but deliberate invasions or unauthorised military transit initiate hostilities.

- Open an empire's dossier from the Galactic Powers panel and choose **Diplomacy** to inspect its relationships, active alliances and pending requests.
- Use **Request Alliance** to propose cooperation against a stronger shared enemy. Both empires must be hostile toward the enemy and geographically able to fight it. AI requests can be accepted or declined through the notification panel.
- Multiple empires can cooperate in a coalition against the same dominant enemy, with each agreement requiring mutual consent. They retain independent fleets and cannot cross one another's territory without breaking their alliance.
- Alliances dissolve when their enemy is defeated or sufficiently weakened. Temporary loss of a shared frontier has a grace period of 30 simulation seconds. Former allies return to friendly relations, but only one empire can ultimately win.

#### Revolts and Betrayals

Empires grow restless after heavy casualties or nuclear strikes. When citizen happiness drops too low, systems may defect:

- Betrayal: A planet joins a neighboring empire
- Revolt: Multiple systems in a sector rise together, forming a new independent rebellion

Maintain morale by capturing new territory or reduce casualties. Neglect invites revolt.

#### Wormholes (Hard and Brutal)

Temporary wormholes can connect distant systems, creating invasion routes around established borders. Translucent purple rings, swirling dust and a flickering path mark a forming wormhole; it cannot be traversed until the formation countdown ends. it cannot be traversed until the formation countdown ends. Cyan marks an open wormhole, and orange warns of imminent closure. Only the closing warning reveals its remaining lifetime. Normal fleet orders automatically consider open wormholes, and ships already inside finish crossing even if the entrance closes. Fleets not yet inside are rerouted; if no permitted route remains they retreat or wait for a legal route. Fleets inside a wormhole are outside normal combat space until they emerge. Hard has infrequent wormholes and longer formation warnings; Brutal has more frequent, less predictable openings. 

### Galaxy Editor

Dominus Stellarum includes a standalone galaxy editor for creating and modifying custom galaxies. This will eventually be used to create a custom galaxy for the storyline.

#### Running the Editor

From the project's root directory, run:

```bash
python editor.py
```

#### Using the Editor

The editor allows you to:

- **Create systems:** Place, move, and delete star systems.
- **Edit systems:** Assign custom names and production values. Unspecified values use defaults.
- **Create hyperlanes:** Connect systems with hyperlanes. Hyperlanes cannot cross or overlap.
- **Place permanent wormholes:** Choose **6 WORMHOLE** and click two distinct stars. Repeat the same pair to remove the connection. Cyan lines and rings mark permanent wormholes. They can cross ordinary hyperlanes, open immediately on all difficulties, and never close. Fleets, flagships and missiles use them through normal movement. Random temporary wormholes remain limited to Hard and Brutal.
- **Place nuclear depots:** Choose **7 NUKE DEPOT**, enter the desired stock in **Depot stock**, and click a star. Orange `N:` markers show authored stocks in the editor. Set the stock to zero and click a star to remove its depot. The first placement switches the map to manual depots, with no additional random stock. The depot mode button switches between random placement and an empty manual list; switching to random clears authored depots. Depots are hidden during play and awarded once to the first owner, including an empire starting on that star.
- **Manage empires:** Click the empire name in the sidebar to open the scrollable **Manage Empires** window. Add a custom empire or copy any default template, edit existing empires, and remove those you do not want. Edits apply only to this galaxy, never to `config.py`.
- **Edit personalities and colours:** On the Profile tab, click a field, type its new value and press Enter. Colours use six-digit hexadecimal RGB values (for example `70AAFF`), with a colour preview. All nine personality attributes can be edited independently.
- **Set initial diplomacy:** The Initial Diplomacy tab edits symmetric starting relationships with every other empire. Values range from -100 to +90; alliances above +90 must be negotiated in-game. Scroll to access longer lists.
- **Set empire starting positions:** Select an empire and choose the Empire Start tool, then click a star. Clear an assigned start or use Place Empire Starts to distribute unassigned empires automatically. Removing an empire clears its start and all relationship entries involving it. Each empire needs a distinct starting system.
- **Generate random galaxies:** Click **GENERATE RANDOM GALAXY**, enter the number of spiral arms and star systems, and generate a galaxy using the same generator as the main game.
- **Save and load galaxies:** Save your creations as human-readable `.galaxy` files and reopen them for further editing.

When the hyperlane tool is selected, hyperlanes become thicker and brighter for easier editing.

Use the mouse wheel to zoom over the map, scroll the sidebar or empire lists, and middle-click drag to pan around the galaxy. Generating a new star layout retains the current empire roster and replaces its starting positions.

#### Playing Custom Galaxies

1. Create or load a galaxy in the editor.
2. Save it.
3. Launch the game using `python main.py`.
4. Select your saved galaxy from the **Galaxy Map** setting in the main menu.
5. Click **Your empire** to open the scrollable selection list, choose a faction from that galaxy and start the game. The custom galaxy determines the star and empire counts; all empires in its roster participate. Random galaxies still use the default empire templates and allow a configurable empire count.

Custom galaxy files use the `galaxy` format. They store every empire's stable ID, name, RGB colour, starting missiles and happiness, personality profile, initial relationships and assigned start, so the file can be shared without any additional definition files. 

Custom empire identities and source galaxy definitions are also preserved in normal campaign saves. The game editor edits initial layouts, not campaign saves; it does not place arbitrary fleets or pre-owned regions.

## Future Work

- Storyline
- Smarter AI's
- Better balance
- Optimisation
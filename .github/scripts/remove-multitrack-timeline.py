from pathlib import Path

path = Path("src/App.tsx")
if not path.is_file():
    raise SystemExit("src/App.tsx is missing; cannot remove the multi-track timeline.")

source = path.read_text()
comment = "        {/* MULTI-TRACK TIMELINE AND EDITOR CONTROLS */}"
section_open = '<section aria-labelledby="section-editor-heading" className="bg-slate-900/70 border border-slate-800/80 rounded-2xl p-5 shadow-sm space-y-4">'
heading = '          <div><h2 id="section-editor-heading"'
tracks = '          <div className="space-y-3 overflow-hidden">'
controls = '          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-2 border-t border-slate-800">'

if source.count(comment) != 1:
    raise SystemExit(f"Expected one multi-track timeline section marker; found {source.count(comment)}")
if source.count(section_open) != 1:
    raise SystemExit(f"Expected one multi-track section wrapper; found {source.count(section_open)}")
start = source.index(comment)
heading_at = source.find(heading, start)
tracks_at = source.find(tracks, heading_at)
controls_at = source.find(controls, tracks_at)
if min(heading_at, tracks_at, controls_at) < 0 or not (start < heading_at < tracks_at < controls_at):
    raise SystemExit("Multi-track section structure did not match; refusing to remove unrelated UI.")

# Keep Smart Motion Selection (including Vertical Scroll) and Transition Presets.
# Remove only the section heading and the passive Images / Voiceover / Music track display.
source = source[:start] + "        {/* EDITOR CONTROLS */}\n" + source[controls_at:]
source = source.replace(section_open, '<section className="bg-slate-900/70 border border-slate-800/80 rounded-2xl p-5 shadow-sm space-y-4">', 1)

required = (
    "Smart Motion Selection",
    "Transition Presets",
    "vertical-scroll",
    "BACKGROUND MUSIC MIXER",
)
missing = [item for item in required if item not in source]
if missing:
    raise SystemExit("Removal validation failed; preserved features missing: " + ", ".join(missing))
if "Multi-track Timeline" in source or "MULTI-TRACK TIMELINE" in source or "section-editor-heading" in source:
    raise SystemExit("Removal validation failed; multi-track timeline UI remains.")

path.write_text(source)
print("Removed the multi-track timeline display; kept Smart Motion Selection, Vertical Scroll, Transition Presets, and Background Music Mixer.")

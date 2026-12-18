# Celestial · Digital Dropkick

## Provenance

The mark is the unmodified site header asset from `public/images/dropkick-guy.png`. Its SHA-256 is `e7fc460095aea999dbf4123be0dcff5f0d8f1998d45e56ba41aedc5d6f2c18c0`. The four original JPEG plates are included with their [image generation prompts](PROMPTS.md). The sky is illustrative. No font or image is fetched over the network.

| Plate | Surface | Instrument |
| --- | --- | --- |
| Horizon | Boot, launcher and host tools | Schwarzschild radius of a non-rotating, uncharged black hole |
| Pelagos | Live desktop, repair guides and library | Ideal radio round trip in vacuum |
| Vesper | Ubuntu card, portable wallpaper, radio and bench | Circular orbit around a solar-mass star |
| Bridge | Map, Cyber and Signal | Special-relativistic time dilation over ten light-years |

The instruments use approximate values and idealized conditions. The pictures, light paths and diagram timings are schematic. The radius follows [OpenStax University Physics, section 13.7](https://openstax.org/books/university-physics-volume-1/pages/13-7-einsteins-theory-of-gravity). The Gravity tab uses softened Newtonian gravity in arbitrary units. Grains have no mutual attraction. Those that leave the simulation or cross the central cutoff are replaced near its outer edge. It is a visual experiment.

## Recompose

Run from the FieldStation512 directory. The checked-in finished artwork is sufficient for a remaster. Regenerating boot and wallpaper artwork uses the local Lato and monospace fonts, Google Chrome and Playwright. Different font and browser builds can change rendered bytes. `CHROME` overrides the executable path.

```bash
node celestial/render.cjs
python3 -B tools/library.py
python3 -B tools/celestial.py
```

The renderer outputs boot, icon, wallpaper and banner assets under `live/project/art`. The library build requires the radio index in a prepared workspace. The last command renders the embedded picker and pins the eight packaged HTML pages. Review and commit template changes only in a source checkout with the placeholder identifiers intact. Never publish the bound tree. Copy the current eight page digests from a verified build into the release manifest. The catalog, menu and drive hashes need to agree with the exact artifacts released.

The private Live source ZIP includes the compiled guest chart at `project/art/chart.html`. For a full checkout, `layer.py` builds it from this directory. Do not mix versions. Keep the matching previous installation hashes with the local installer for rollback. Replace older copies of the optional Windows and Mac AutoOpen watchers on trusted shop computers after the HTML changes.

## Checks

Run `python3 -B tools/check.py` from a clean checkout. Run `node tests/celestial.cjs "$VENTOY"` against a complete verified library. It checks navigation, retained controls, all instruments, animation controls and narrow screens, with picker requests intercepted. The host picker tests do not start a VM. Test the actual GRUB display, persistent work mount, desktop and input devices separately.

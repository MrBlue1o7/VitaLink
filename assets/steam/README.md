# Vita Link: Steam and GitHub artwork

Black-and-white art approved by Avrey on 2026-12-09: a Vita linked to a Steam Deck by a cable drawn as a heart.

| File | Size | Use |
| --- | --- | --- |
| `hero-original.png` | 1344x756 | The approved hero, untouched. |
| `icon-original.jpg` | 1024x1024 | The approved icon, untouched. |
| `hero.png` | 3840x1240 | Steam library hero for the Vita Link non-Steam shortcut. |
| `icon.png` | 256x256 | Shortcut icon in Steam. |
| `icon-512.png` | 512x512 | Larger icon, for places that want more resolution. |
| `social-preview.png` | 1280x640 | GitHub social preview (under 1 MB). Uploaded by hand in the repo's Settings, Social preview. |

The resized files keep the original proportions. Nothing is stretched. `hero.png` trims some of the
empty black above and below the drawing, then adds black on the left and right to reach the wide
Steam hero shape. `social-preview.png` trims a thin strip of empty black from the top and bottom.

## Set the art on the Steam shortcut (Steam Deck, Desktop Mode)

1. Open Steam in Desktop Mode and find **Vita Link** in your Library.
2. **Icon:** right-click Vita Link, choose **Properties**, click the icon square next to the name, and pick `icon.png`.
3. **Hero:** right-click Vita Link, choose **Manage**, then **Set custom artwork**, and pick `hero.png`.
   In some Steam versions this is under **Manage**, **Set custom background**.

## PS Vita LiveArea art (`assets/vita/`, for a future Vita-side VPK)

| File | Size | Use |
| --- | --- | --- |
| `assets/vita/icon0.png` | 128x128 | LiveArea icon, made from the icon art. |
| `assets/vita/bg0.png` | 840x500 | LiveArea background, made from the hero art, scaled to fit the width with black added above and below. |
| `assets/vita/startup.png` | 280x158 | Startup image, made from the hero art. |

All three are 8-bit indexed palette PNGs (PNG color type 3), which the Vita requires. Nothing is stretched.

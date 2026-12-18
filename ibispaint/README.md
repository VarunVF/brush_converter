# ibisPaint QR research tools

Work in progress: ibisPaint brushes are not loadable yet. These tools help map
the decoded QR payload.

- `diff_qr.py`: decodes two or more brush QR exports (or decoded `.bin`
  files) and prints every byte that differs, with big-endian u32/f32 values
  and the known field it falls in. `--dump DIR` saves the decoded payloads.
  Needs `pip install zxing-cpp pillow`. Use the exported image, not a
  screenshot or a cropped/recompressed copy.
- `ibispaint_qr.hexpat`: ImHex pattern for a decoded payload (`.bin` from
  `--dump`).

Workflow: export the same brush twice, changing one setting, then run
`python ibispaint/diff_qr.py before.png after.png`.

Field names marked tentative or unknown are guesses. Offsets after the name
string shift with the name length.

# PDF.js (vendored)

`pdfjs-dist` 6.4.299 from the npm registry (tarball integrity checked against
the registry's sha512), Apache-2.0 (`LICENSE`). Only what `corpus web` loads
at run time is kept:

- `pdf.min.mjs`, `pdf.worker.min.mjs`: the library and its worker
- `cmaps/`: character maps, for CJK fonts
- `standard_fonts/`: the 14 standard PDF fonts, for PDFs that don't embed them
- `wasm/`: decoders for JPEG 2000 (OpenJPEG, BSD-2), JBIG2 (PDFium, BSD-3) and
  colour profiles (qcms, MIT); their licences are beside them. Also the
  JavaScript versions of the JPEG 2000 and JBIG2 decoders
  (`openjpeg_nowasm_fallback.js`, `jbig2_nowasm_fallback.js`), which the
  worker imports when the WebAssembly module will not load (a browser without
  WebAssembly SIMD).
- `iccs/`: a CMYK colour profile (CC0)

`wasm/openjpeg.wasm` is not the one in the package. That one uses
WebAssembly relaxed SIMD, which Safari's WebKit (macOS 26.5, and so a Tauri
window) refuses ("relaxed simd instructions not supported"): PDF.js then uses
the JavaScript decoder, 5-6 times slower (0.9-1.7 s a page of `owen1842a`
against 0.16-0.19 s; 5.1 s against 0.87 s for a photographic plate). Ours is
built from the same sources with `-mrelaxed-simd` left out, plain SIMD kept:

- https://github.com/mozilla/pdf.js.openjpeg at `13eaf13` (the revision
  PDF.js 6.4.299 ships: "Update to 8314119b"), and OpenJPEG at `8314119b`
  with that repository's buffer-stream patch applied
- Emscripten 7.0.5 (Homebrew), the repository's `compile_lib.sh` and
  `compile.sh` for `BUILD_TYPE=wasm`, with
  `CFLAGS="-O3 -msimd128 -msse"` in both in place of
  `"-O3 -msimd128 -msse -mrelaxed-simd"`
- sha256 `57177005f076ebb2a7629a587eadb6dc2071ed72023ad62f2fa9bf6c47fb4133`

Its imports and exports are the package module's, name for name (checked
against the glue in `pdf.worker.min.mjs`), and it draws the same pixels.
`jbig2.wasm` and `qcms_bg.wasm` use no relaxed SIMD and are as packaged.
On an upgrade, check the new `openjpeg.wasm` (binaryen:
`wasm-opt --all-features --disable-relaxed-simd openjpeg.wasm -o /dev/null`
reports errors when it uses relaxed SIMD) and rebuild it the same way from the
`pdf.js.openjpeg` revision the new release names.

Left out: the viewer application, the JavaScript sandbox, the legacy build
and the source maps.

To upgrade, replace these files from the new release's package (apart from
`openjpeg.wasm`, above) and update the version here.

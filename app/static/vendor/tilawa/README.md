# Tilawa, for the "Recite" page

`tilawa-2.4.0.min.js` is Tilawa (https://tilawa.dev, `@tilawa/core` 2.4.0,
MIT) and the ONNX Runtime for the web it runs on (`onnxruntime-web` 1.30.0,
MIT, © Microsoft Corporation), bundled into one ES module so the app keeps
its rule of no build step. Nothing in it was edited by hand.

Tilawa follows a reciter word by word and flags memorization slips (a wrong,
missed or added word, a skipped passage), entirely on the reader's phone: the
voice is never uploaded. On first use the browser downloads, from
`https://tilawa.dev/v3/`, the listening model (25 MB "lite" on phones, 68 MB
"full" elsewhere), Tilawa's Quran reference (8.5 MB) and the ONNX Runtime's
WebAssembly (28 MB), checks each against its SHA-256 and keeps them in the
browser's Cache API. Tilawa sends its team anonymous usage counts (never
audio, words or Quran positions; https://github.com/yazinsai/tilawa/blob/main/docs/telemetry.md).

The models' weights are CC BY 4.0; their training data and credits are in
`NOTICE-tilawa.md`. Tilawa's code licence is `LICENSE-tilawa.txt`; the ONNX
Runtime's licence is at https://github.com/microsoft/onnxruntime/blob/main/LICENSE
(its notices are kept at the end of the bundle).

## How it was made (12 Dec 2026)

```sh
npm i @tilawa/core@2.4.0 onnxruntime-web@1.30.0 esbuild@0.25
cat > entry.mjs <<'EOF'
export { createTilawa, prepareMicrophone } from "@tilawa/core/web";
export { ayahsRecited, MicrophoneError, TilawaLoadError, ModelIntegrityError, ModelBudgetError, SessionEndedError, SDK_VERSION } from "@tilawa/core";
EOF
npx esbuild entry.mjs --bundle --format=esm --platform=browser --target=es2020 \
  --minify --legal-comments=eof --outfile=tilawa-2.4.0.min.js
```

The ONNX Runtime version must be one tilawa.dev hosts the WebAssembly for
(`https://tilawa.dev/v3/manifest.json`, `"ort"`). To update Tilawa, make a new
file with the new version in its name and point `app/static/js/recite.js` at it.

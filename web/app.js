// E-Ink key editer フロントエンド (GitHub Pages / ローカルサーバー両対応)

const SIDE = 240;

// 6色 E-Ink パレット定義
const PALETTE = [
  { id: 0, name: "黒", r: 0x00, g: 0x00, b: 0x00 },
  { id: 1, name: "白", r: 0xff, g: 0xff, b: 0xff },
  { id: 2, name: "赤", r: 0xff, g: 0x00, b: 0x00 },
  { id: 3, name: "黄", r: 0xff, g: 0xff, b: 0x00 },
  { id: 5, name: "緑", r: 0x00, g: 0xa0, b: 0x40 },
  { id: 7, name: "青", r: 0x00, g: 0x50, b: 0xff },
];

// 状態
const state = {
  sourceImage: null, // HTMLImageElement or HTMLCanvasElement
  fitMode: "cover",  // cover | contain | stretch
  zoom: 1.0,
  rotation: 0,       // 0 | 90 | 180 | 270
  panX: 0,           // 出力ピクセル基準オフセット
  panY: 0,
  saturation: 120,
  contrast: 105,
  brightness: 100,
  quantizeMode: "floyd_steinberg",
  dragTarget: "image", // image | text
  text: "",
  textFont: "sans-serif",
  textBold: true,
  textColorId: 0,      // 黒
  textBgColorId: 1,    // 白帯 (null なら帯なし)
  textAlign: "center", // left | center | right
  textSize: 24,
  textRotation: 0,
  textX: 120,
  textY: 195,
  latestColorIds: null, // Int32Array(57600) or null (exactモード不一致時)
  localServerAvailable: false,
  readerOk: false,
  tagOk: false,
  transferring: false,
  pollTimer: null,
  preflightTimer: null,
};

// DOM 参照
const editCanvas = document.getElementById("editCanvas");
const editCtx = editCanvas.getContext("2d", { willReadFrequently: true });
const editCanvasLabel = document.getElementById("editCanvasLabel");
const previewCanvas = document.getElementById("previewCanvas");
const previewCtx = previewCanvas.getContext("2d");
const modalPreviewCanvas = document.getElementById("modalPreviewCanvas");
const modalPreviewCtx = modalPreviewCanvas.getContext("2d");

// 文字オーバーレイ用オフスクリーンキャンバス（6色スナップ用）
const textLayerCanvas = document.createElement("canvas");
textLayerCanvas.width = SIDE;
textLayerCanvas.height = SIDE;
const textLayerCtx = textLayerCanvas.getContext("2d", { willReadFrequently: true });

const editorTabs = document.getElementById("editorTabs");
const tabPanelImage = document.getElementById("tabPanelImage");
const tabPanelText = document.getElementById("tabPanelText");
const textTabDot = document.getElementById("textTabDot");

const dragTargetGroup = document.getElementById("dragTargetGroup");
const textInput = document.getElementById("textInput");
const textFont = document.getElementById("textFont");
const fontLoadStatus = document.getElementById("fontLoadStatus");
const textBold = document.getElementById("textBold");
const textColorSwatches = document.getElementById("textColorSwatches");
const textBgSwatches = document.getElementById("textBgSwatches");
const textAlignGroup = document.getElementById("textAlignGroup");
const textSizeRange = document.getElementById("textSizeRange");
const textSizeVal = document.getElementById("textSizeVal");
const textRotRange = document.getElementById("textRotRange");
const textRotVal = document.getElementById("textRotVal");
const textXRange = document.getElementById("textXRange");
const textYRange = document.getElementById("textYRange");
const textPosVal = document.getElementById("textPosVal");

const fileInput = document.getElementById("fileInput");
const dropZone = document.getElementById("dropZone");
const fitModeGroup = document.getElementById("fitModeGroup");
const zoomRange = document.getElementById("zoomRange");
const zoomVal = document.getElementById("zoomVal");
const rotRange = document.getElementById("rotRange");
const rotVal = document.getElementById("rotVal");
const satRange = document.getElementById("satRange");
const satVal = document.getElementById("satVal");
const conRange = document.getElementById("conRange");
const conVal = document.getElementById("conVal");
const briRange = document.getElementById("briRange");
const briVal = document.getElementById("briVal");
const quantizeMode = document.getElementById("quantizeMode");
const quantizeWarning = document.getElementById("quantizeWarning");

const serverModeBadge = document.getElementById("serverModeBadge");
const webOnlyNotice = document.getElementById("webOnlyNotice");
const localTransferArea = document.getElementById("localTransferArea");
const readerSelect = document.getElementById("readerSelect");
const transferProfile = document.getElementById("transferProfile");
const preflightReadyBadge = document.getElementById("preflightReadyBadge");
const readerStatusBadge = document.getElementById("readerStatusBadge");
const readerStatusDetail = document.getElementById("readerStatusDetail");
const tagStatusBadge = document.getElementById("tagStatusBadge");
const tagStatusDetail = document.getElementById("tagStatusDetail");

const errorGuideCard = document.getElementById("errorGuideCard");
const errorGuideTitle = document.getElementById("errorGuideTitle");
const errorGuideCause = document.getElementById("errorGuideCause");
const errorGuideSteps = document.getElementById("errorGuideSteps");
const errorGuideRaw = document.getElementById("errorGuideRaw");
const btnProbe = document.getElementById("btnProbe");
const btnTransfer = document.getElementById("btnTransfer");
const btnCancel = document.getElementById("btnCancel");
const progressCard = document.getElementById("progressCard");
const transferSpinner = document.getElementById("transferSpinner");
const transferStateLabel = document.getElementById("transferStateLabel");
const transferPercent = document.getElementById("transferPercent");
const progressBar = document.getElementById("progressBar");
const transferMessage = document.getElementById("transferMessage");
const logOutput = document.getElementById("logOutput");

const confirmModal = document.getElementById("confirmModal");
const modalReaderName = document.getElementById("modalReaderName");
const modalQuantizeName = document.getElementById("modalQuantizeName");

function exactColorId(r, g, b) {
  if (r === 0 && g === 0 && b === 0) return 0;
  if (r === 255 && g === 255 && b === 255) return 1;
  if (r === 255 && g === 0 && b === 0) return 2;
  if (r === 255 && g === 255 && b === 0) return 3;
  if ((r === 0 && g === 160 && b === 64) || (r === 0 && g === 255 && b === 0)) return 5;
  if ((r === 0 && g === 80 && b === 255) || (r === 0 && g === 0 && b === 255)) return 7;
  return null;
}

function nearestPaletteIndex(r, g, b) {
  let best = 0;
  let bestDist = Infinity;
  for (let i = 0; i < PALETTE.length; i++) {
    const p = PALETTE[i];
    const dr = r - p.r;
    const dg = g - p.g;
    const db = b - p.b;
    const d = dr * dr + dg * dg + db * db;
    if (d < bestDist) {
      bestDist = d;
      best = i;
    }
  }
  return best;
}

function createSampleCanvas() {
  const c = document.createElement("canvas");
  c.width = SIDE;
  c.height = SIDE;
  const ctx = c.getContext("2d");

  // 6色カラーバー + テキスト風の図形サンプル
  const stripeW = SIDE / PALETTE.length;
  PALETTE.forEach((p, idx) => {
    ctx.fillStyle = `rgb(${p.r},${p.g},${p.b})`;
    ctx.fillRect(idx * stripeW, 0, stripeW, 140);
  });

  // 下半分: 白背景に6色ドットと枠線
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 140, SIDE, 100);
  ctx.strokeStyle = "#000000";
  ctx.lineWidth = 4;
  ctx.strokeRect(8, 148, SIDE - 16, 84);

  ctx.fillStyle = "#000000";
  ctx.font = "bold 20px sans-serif";
  ctx.textAlign = "center";
  ctx.fillText("E-Ink key editer", SIDE / 2, 186);

  ctx.fillStyle = "#ff0000";
  ctx.font = "bold 16px sans-serif";
  ctx.fillText("240x240 6-COLOR", SIDE / 2, 214);
  return c;
}

function paletteById(id) {
  return PALETTE.find((p) => p.id === id) || PALETTE[0];
}

function drawTextOverlay(ctx, layerType) {
  // layerType: "both" | "bg" | "fg"
  const rawText = state.text;
  if (!rawText || rawText.trim() === "") return;

  const lines = rawText.replace(/\r\n/g, "\n").split("\n");
  const fontSize = state.textSize;
  const lineHeight = Math.round(fontSize * 1.28);
  const padX = Math.max(4, Math.round(fontSize * 0.25));
  const padY = Math.max(2, Math.round(fontSize * 0.14));
  const weight = state.textBold ? "bold " : "";
  const fg = paletteById(state.textColorId);
  const bg = state.textBgColorId !== null ? paletteById(state.textBgColorId) : null;

  ctx.save();
  ctx.translate(state.textX, state.textY);
  ctx.rotate((state.textRotation * Math.PI) / 180);
  ctx.font = `${weight}${fontSize}px ${state.textFont}`;
  ctx.textAlign = state.textAlign;
  ctx.textBaseline = "middle";

  const totalHeight = lineHeight * lines.length;
  const startY = -totalHeight / 2 + lineHeight / 2;

  if ((layerType === "both" || layerType === "bg") && bg) {
    ctx.fillStyle = `rgb(${bg.r},${bg.g},${bg.b})`;
    lines.forEach((line, idx) => {
      if (line === "") return;
      const metrics = ctx.measureText(line);
      const w = metrics.width;
      let rectX = -w / 2;
      if (state.textAlign === "left") rectX = 0;
      else if (state.textAlign === "right") rectX = -w;
      const cy = startY + idx * lineHeight;
      ctx.fillRect(
        rectX - padX,
        cy - fontSize / 2 - padY,
        w + padX * 2,
        fontSize + padY * 2
      );
    });
  }

  if (layerType === "both" || layerType === "fg") {
    ctx.fillStyle = `rgb(${fg.r},${fg.g},${fg.b})`;
    lines.forEach((line, idx) => {
      if (line === "") return;
      const cy = startY + idx * lineHeight;
      ctx.fillText(line, 0, cy);
    });
  }

  ctx.restore();
}

function applySharpTextToSixColor(colorIds, outData) {
  if (!state.text || state.text.trim() === "") return;

  // 1. 行の帯を厳密6色で上書き
  if (state.textBgColorId !== null) {
    const bg = paletteById(state.textBgColorId);
    textLayerCtx.clearRect(0, 0, SIDE, SIDE);
    drawTextOverlay(textLayerCtx, "bg");
    const bgPixels = textLayerCtx.getImageData(0, 0, SIDE, SIDE).data;
    for (let i = 0; i < SIDE * SIDE; i++) {
      if (bgPixels[i * 4 + 3] >= 128) {
        colorIds[i] = bg.id;
        outData[i * 4] = bg.r;
        outData[i * 4 + 1] = bg.g;
        outData[i * 4 + 2] = bg.b;
        outData[i * 4 + 3] = 255;
      }
    }
  }

  // 2. 文字を厳密6色で上書き（細字も掠れにくい閾値 100）
  const fg = paletteById(state.textColorId);
  textLayerCtx.clearRect(0, 0, SIDE, SIDE);
  drawTextOverlay(textLayerCtx, "fg");
  const fgPixels = textLayerCtx.getImageData(0, 0, SIDE, SIDE).data;
  for (let i = 0; i < SIDE * SIDE; i++) {
    if (fgPixels[i * 4 + 3] >= 100) {
      colorIds[i] = fg.id;
      outData[i * 4] = fg.r;
      outData[i * 4 + 1] = fg.g;
      outData[i * 4 + 2] = fg.b;
      outData[i * 4 + 3] = 255;
    }
  }
}

function renderAll() {
  if (!state.sourceImage) return;

  // 1. 編集キャンバスへの描画（白背景で透過を不透明化）
  editCtx.save();
  editCtx.fillStyle = "#ffffff";
  editCtx.fillRect(0, 0, SIDE, SIDE);

  editCtx.filter = `brightness(${state.brightness}%) contrast(${state.contrast}%) saturate(${state.saturation}%)`;
  editCtx.translate(SIDE / 2 + state.panX, SIDE / 2 + state.panY);
  editCtx.rotate((state.rotation * Math.PI) / 180);

  const srcW = state.sourceImage.width;
  const srcH = state.sourceImage.height;
  const rad = (state.rotation * Math.PI) / 180;
  const cos = Math.abs(Math.cos(rad));
  const sin = Math.abs(Math.sin(rad));

  let drawW = SIDE;
  let drawH = SIDE;
  if (state.fitMode === "cover") {
    const scale = Math.max(SIDE / srcW, SIDE / srcH) * state.zoom;
    drawW = srcW * scale;
    drawH = srcH * scale;
  } else if (state.fitMode === "contain") {
    const effW = srcW * cos + srcH * sin;
    const effH = srcW * sin + srcH * cos;
    const scale = Math.min(SIDE / effW, SIDE / effH) * state.zoom;
    drawW = srcW * scale;
    drawH = srcH * scale;
  } else {
    drawW = SIDE * state.zoom;
    drawH = SIDE * state.zoom;
  }

  editCtx.drawImage(state.sourceImage, -drawW / 2, -drawH / 2, drawW, drawH);
  editCtx.restore();

  // 2. 6色変換 & プレビュー描画
  const srcData = editCtx.getImageData(0, 0, SIDE, SIDE).data;
  const outImg = previewCtx.createImageData(SIDE, SIDE);
  const outData = outImg.data;
  const colorIds = new Int32Array(SIDE * SIDE);
  const mode = state.quantizeMode;

  quantizeWarning.classList.add("hidden");
  quantizeWarning.textContent = "";

  if (mode === "exact") {
    let invalidCount = 0;
    for (let i = 0; i < SIDE * SIDE; i++) {
      const r = srcData[i * 4];
      const g = srcData[i * 4 + 1];
      const b = srcData[i * 4 + 2];
      const id = exactColorId(r, g, b);
      if (id === null) {
        invalidCount++;
        colorIds[i] = 1;
        outData[i * 4] = 255;
        outData[i * 4 + 1] = 0;
        outData[i * 4 + 2] = 255; // 不正画素をマゼンタで可視化
        outData[i * 4 + 3] = 255;
      } else {
        colorIds[i] = id;
        const p = PALETTE.find((x) => x.id === id);
        outData[i * 4] = p.r;
        outData[i * 4 + 1] = p.g;
        outData[i * 4 + 2] = p.b;
        outData[i * 4 + 3] = 255;
      }
    }
    if (invalidCount > 0) {
      state.latestColorIds = null;
      quantizeWarning.textContent = `6色以外の画素が ${invalidCount} 個あります。一般画像はディザリングまたは最近傍を選んでください。`;
      quantizeWarning.classList.remove("hidden");
    } else {
      applySharpTextToSixColor(colorIds, outData);
      previewCtx.putImageData(outImg, 0, 0);
      state.latestColorIds = colorIds;
    }
    drawTextOverlay(editCtx, "both");
    updateTransferButtonState();
    return;
  }

  if (mode === "nearest") {
    for (let i = 0; i < SIDE * SIDE; i++) {
      const idx = nearestPaletteIndex(srcData[i * 4], srcData[i * 4 + 1], srcData[i * 4 + 2]);
      const p = PALETTE[idx];
      colorIds[i] = p.id;
      outData[i * 4] = p.r;
      outData[i * 4 + 1] = p.g;
      outData[i * 4 + 2] = p.b;
      outData[i * 4 + 3] = 255;
    }
  } else {
    // 誤差拡散 (Floyd-Steinberg / Atkinson)
    const buf = new Float32Array(SIDE * SIDE * 3);
    for (let i = 0; i < SIDE * SIDE; i++) {
      buf[i * 3] = srcData[i * 4];
      buf[i * 3 + 1] = srcData[i * 4 + 1];
      buf[i * 3 + 2] = srcData[i * 4 + 2];
    }

    const kernel =
      mode === "atkinson"
        ? [
            [1, 0, 1 / 8],
            [2, 0, 1 / 8],
            [-1, 1, 1 / 8],
            [0, 1, 1 / 8],
            [1, 1, 1 / 8],
            [0, 2, 1 / 8],
          ]
        : [
            [1, 0, 7 / 16],
            [-1, 1, 3 / 16],
            [0, 1, 5 / 16],
            [1, 1, 1 / 16],
          ];

    for (let y = 0; y < SIDE; y++) {
      for (let x = 0; x < SIDE; x++) {
        const i = y * SIDE + x;
        const r = Math.max(0, Math.min(255, buf[i * 3]));
        const g = Math.max(0, Math.min(255, buf[i * 3 + 1]));
        const b = Math.max(0, Math.min(255, buf[i * 3 + 2]));
        const pIdx = nearestPaletteIndex(r, g, b);
        const p = PALETTE[pIdx];

        colorIds[i] = p.id;
        outData[i * 4] = p.r;
        outData[i * 4 + 1] = p.g;
        outData[i * 4 + 2] = p.b;
        outData[i * 4 + 3] = 255;

        const er = r - p.r;
        const eg = g - p.g;
        const eb = b - p.b;

        for (let k = 0; k < kernel.length; k++) {
          const nx = x + kernel[k][0];
          const ny = y + kernel[k][1];
          const w = kernel[k][2];
          if (nx >= 0 && nx < SIDE && ny >= 0 && ny < SIDE) {
            const ni = (ny * SIDE + nx) * 3;
            buf[ni] += er * w;
            buf[ni + 1] += eg * w;
            buf[ni + 2] += eb * w;
          }
        }
      }
    }
  }

  applySharpTextToSixColor(colorIds, outData);
  previewCtx.putImageData(outImg, 0, 0);
  drawTextOverlay(editCtx, "both");
  state.latestColorIds = colorIds;
  updateTransferButtonState();
}

function updateTransferButtonState() {
  const canTransfer =
    state.localServerAvailable &&
    !state.transferring &&
    state.latestColorIds !== null &&
    readerSelect.value !== "" &&
    state.readerOk &&
    state.tagOk;
  btnTransfer.disabled = !canTransfer;
  btnProbe.disabled = !state.localServerAvailable || state.transferring || readerSelect.value === "" || !state.readerOk;
}

function showErrorGuide(guide, fallbackMessage) {
  if (!guide) {
    guide = {
      title: "エラーが発生しました",
      cause: fallbackMessage || "通信または処理に失敗しました。",
      steps: [
        "キーホルダーをリーダーから一度離して2〜3秒待ち、置き直してください。",
        "「NFCリーダー認識」「キーホルダー認識」がどちらもOKになってから再試行してください。",
      ],
      raw: fallbackMessage || "",
    };
  }
  errorGuideTitle.textContent = guide.title || "エラーが発生しました";
  errorGuideCause.textContent = guide.cause || "";
  errorGuideSteps.innerHTML = "";
  (guide.steps || []).forEach((step) => {
    const li = document.createElement("li");
    li.textContent = step;
    errorGuideSteps.appendChild(li);
  });
  errorGuideRaw.textContent = guide.raw || fallbackMessage || "";
  errorGuideCard.classList.remove("hidden");
}

function hideErrorGuide() {
  errorGuideCard.classList.add("hidden");
}

document.getElementById("btnCloseErrorGuide").addEventListener("click", hideErrorGuide);

function setRotation(deg) {
  let normalized = ((deg + 180) % 360 + 360) % 360 - 180;
  if (normalized === -180 && deg > 0) normalized = 180;
  state.rotation = normalized;
  rotRange.value = String(normalized);
  rotVal.textContent = `${normalized > 0 ? "+" : ""}${normalized}°`;
  renderAll();
}

function loadImageFile(file) {
  if (!file || !file.type.startsWith("image/")) return;
  const url = URL.createObjectURL(file);
  const img = new Image();
  img.onload = () => {
    URL.revokeObjectURL(url);
    state.sourceImage = img;
    state.panX = 0;
    state.panY = 0;
    state.zoom = 1.0;
    zoomRange.value = "100";
    zoomVal.textContent = "100%";
    setRotation(0);
  };
  img.src = url;
}

// --- イベント設定 ---
fileInput.addEventListener("change", (e) => {
  if (e.target.files && e.target.files[0]) {
    loadImageFile(e.target.files[0]);
  }
});

dropZone.addEventListener("dragover", (e) => {
  e.preventDefault();
  dropZone.classList.add("drag-over");
});

dropZone.addEventListener("dragleave", () => {
  dropZone.classList.remove("drag-over");
});

dropZone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropZone.classList.remove("drag-over");
  if (e.dataTransfer.files && e.dataTransfer.files[0]) {
    loadImageFile(e.dataTransfer.files[0]);
  }
});

// キャンバス上のドラッグ移動 & ホイールズーム
let dragging = false;
let dragStartX = 0;
let dragStartY = 0;
let panStartX = 0;
let panStartY = 0;

editCanvas.addEventListener("pointerdown", (e) => {
  dragging = true;
  dragStartX = e.clientX;
  dragStartY = e.clientY;
  if (state.dragTarget === "text") {
    panStartX = state.textX;
    panStartY = state.textY;
  } else {
    panStartX = state.panX;
    panStartY = state.panY;
  }
  editCanvas.setPointerCapture(e.pointerId);
});

editCanvas.addEventListener("pointermove", (e) => {
  if (!dragging) return;
  const dx = e.clientX - dragStartX;
  const dy = e.clientY - dragStartY;
  if (state.dragTarget === "text") {
    state.textX = Math.max(0, Math.min(SIDE, Math.round(panStartX + dx)));
    state.textY = Math.max(0, Math.min(SIDE, Math.round(panStartY + dy)));
    textXRange.value = String(state.textX);
    textYRange.value = String(state.textY);
    textPosVal.textContent = `${state.textX}, ${state.textY}`;
  } else {
    state.panX = panStartX + dx;
    state.panY = panStartY + dy;
  }
  renderAll();
});

editCanvas.addEventListener("pointerup", () => {
  dragging = false;
});

editCanvas.addEventListener(
  "wheel",
  (e) => {
    e.preventDefault();
    const delta = e.deltaY < 0 ? 10 : -10;
    const next = Math.max(100, Math.min(500, Number(zoomRange.value) + delta));
    zoomRange.value = String(next);
    state.zoom = next / 100;
    zoomVal.textContent = `${next}%`;
    renderAll();
  },
  { passive: false }
);

fitModeGroup.addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-fit]");
  if (!btn) return;
  fitModeGroup.querySelectorAll("button").forEach((b) => b.classList.remove("active"));
  btn.classList.add("active");
  state.fitMode = btn.dataset.fit;
  state.panX = 0;
  state.panY = 0;
  renderAll();
});

zoomRange.addEventListener("input", () => {
  state.zoom = Number(zoomRange.value) / 100;
  zoomVal.textContent = `${zoomRange.value}%`;
  renderAll();
});

satRange.addEventListener("input", () => {
  state.saturation = Number(satRange.value);
  satVal.textContent = `${satRange.value}%`;
  renderAll();
});

conRange.addEventListener("input", () => {
  state.contrast = Number(conRange.value);
  conVal.textContent = `${conRange.value}%`;
  renderAll();
});

briRange.addEventListener("input", () => {
  state.brightness = Number(briRange.value);
  briVal.textContent = `${briRange.value}%`;
  renderAll();
});

quantizeMode.addEventListener("change", () => {
  state.quantizeMode = quantizeMode.value;
  renderAll();
});

rotRange.addEventListener("input", () => {
  setRotation(Number(rotRange.value));
});

document.getElementById("btnRotLeft").addEventListener("click", () => {
  setRotation(state.rotation - 90);
});

document.getElementById("btnRotZero").addEventListener("click", () => {
  setRotation(0);
});

document.getElementById("btnRotRight").addEventListener("click", () => {
  setRotation(state.rotation + 90);
});

document.getElementById("btnResetCrop").addEventListener("click", () => {
  state.panX = 0;
  state.panY = 0;
  state.zoom = 1.0;
  zoomRange.value = "100";
  zoomVal.textContent = "100%";
  setRotation(0);
});

document.getElementById("btnPresetVivid").addEventListener("click", () => {
  state.saturation = 135;
  state.contrast = 110;
  state.brightness = 102;
  satRange.value = "135";
  conRange.value = "110";
  briRange.value = "102";
  satVal.textContent = "135%";
  conVal.textContent = "110%";
  briVal.textContent = "102%";
  renderAll();
});

document.getElementById("btnPresetNeutral").addEventListener("click", () => {
  state.saturation = 100;
  state.contrast = 100;
  state.brightness = 100;
  satRange.value = "100";
  conRange.value = "100";
  briRange.value = "100";
  satVal.textContent = "100%";
  conVal.textContent = "100%";
  briVal.textContent = "100%";
  renderAll();
});

document.getElementById("btnSample").addEventListener("click", () => {
  state.sourceImage = createSampleCanvas();
  state.panX = 0;
  state.panY = 0;
  state.zoom = 1.0;
  zoomRange.value = "100";
  zoomVal.textContent = "100%";
  setRotation(0);
});

document.getElementById("btnDownloadPng").addEventListener("click", () => {
  const link = document.createElement("a");
  link.download = "eink-key-240x240-6color.png";
  link.href = previewCanvas.toDataURL("image/png");
  link.click();
});

function setDragTarget(target) {
  state.dragTarget = target;
  dragTargetGroup.querySelectorAll("button").forEach((b) => {
    b.classList.toggle("active", b.dataset.drag === target);
  });
  editCanvasLabel.textContent =
    target === "text"
      ? "編集（ドラッグで文字移動 / ホイールで画像拡大縮小）"
      : "編集（ドラッグで画像移動 / ホイールで拡大縮小）";
}

function updateTextTabIndicator() {
  const hasText = Boolean(state.text && state.text.trim() !== "");
  textTabDot.classList.toggle("hidden", !hasText);
}

editorTabs.addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-tab]");
  if (!btn) return;
  const tab = btn.dataset.tab;
  editorTabs.querySelectorAll("button").forEach((b) => {
    const active = b.dataset.tab === tab;
    b.classList.toggle("active", active);
    b.setAttribute("aria-selected", String(active));
  });
  tabPanelImage.classList.toggle("hidden", tab !== "image");
  tabPanelText.classList.toggle("hidden", tab !== "text");
  setDragTarget(tab === "text" ? "text" : "image");
});

// --- 文字編集イベント ---
dragTargetGroup.addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-drag]");
  if (!btn) return;
  setDragTarget(btn.dataset.drag);
});

textInput.addEventListener("input", () => {
  state.text = textInput.value;
  updateTextTabIndicator();
  renderAll();
});

textFont.addEventListener("change", () => {
  state.textFont = textFont.value;
  renderAll();
});

textBold.addEventListener("change", () => {
  state.textBold = textBold.checked;
  renderAll();
});

document.getElementById("btnLoadFonts").addEventListener("click", async () => {
  if (typeof window.queryLocalFonts !== "function") {
    fontLoadStatus.textContent = "（このブラウザはPCフォント自動読込に未対応です）";
    return;
  }
  fontLoadStatus.textContent = "読み込み中...";
  try {
    const fonts = await window.queryLocalFonts();
    const families = Array.from(new Set(fonts.map((f) => f.family))).sort((a, b) =>
      a.localeCompare(b, "ja")
    );
    const current = textFont.value;
    // 既存のカスタムグループがあれば差し替え
    const oldGroup = textFont.querySelector("optgroup[data-local-fonts]");
    if (oldGroup) oldGroup.remove();
    const group = document.createElement("optgroup");
    group.label = `PCのインストール済みフォント (${families.length}件)`;
    group.dataset.localFonts = "1";
    families.forEach((fam) => {
      const opt = document.createElement("option");
      opt.value = `"${fam.replace(/"/g, '\\"')}", sans-serif`;
      opt.textContent = fam;
      group.appendChild(opt);
    });
    textFont.appendChild(group);
    textFont.value = current;
    fontLoadStatus.textContent = `（${families.length}件のフォントを読込済）`;
  } catch (err) {
    fontLoadStatus.textContent = "（権限が拒否されたか読み込みに失敗しました）";
  }
});

textColorSwatches.addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-color]");
  if (!btn) return;
  textColorSwatches.querySelectorAll("button").forEach((b) => b.classList.remove("active"));
  btn.classList.add("active");
  state.textColorId = Number(btn.dataset.color);
  renderAll();
});

textBgSwatches.addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-bg]");
  if (!btn) return;
  textBgSwatches.querySelectorAll("button").forEach((b) => b.classList.remove("active"));
  btn.classList.add("active");
  state.textBgColorId = btn.dataset.bg === "none" ? null : Number(btn.dataset.bg);
  renderAll();
});

textAlignGroup.addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-align]");
  if (!btn) return;
  textAlignGroup.querySelectorAll("button").forEach((b) => b.classList.remove("active"));
  btn.classList.add("active");
  state.textAlign = btn.dataset.align;
  renderAll();
});

textSizeRange.addEventListener("input", () => {
  state.textSize = Number(textSizeRange.value);
  textSizeVal.textContent = `${state.textSize}px`;
  renderAll();
});

textRotRange.addEventListener("input", () => {
  state.textRotation = Number(textRotRange.value);
  textRotVal.textContent = `${state.textRotation > 0 ? "+" : ""}${state.textRotation}°`;
  renderAll();
});

document.getElementById("btnTextRotZero").addEventListener("click", () => {
  state.textRotation = 0;
  textRotRange.value = "0";
  textRotVal.textContent = "0°";
  renderAll();
});

function updateTextPosFromSliders() {
  state.textX = Number(textXRange.value);
  state.textY = Number(textYRange.value);
  textPosVal.textContent = `${state.textX}, ${state.textY}`;
  renderAll();
}

textXRange.addEventListener("input", updateTextPosFromSliders);
textYRange.addEventListener("input", updateTextPosFromSliders);

document.getElementById("btnTextPosReset").addEventListener("click", () => {
  state.textX = 120;
  state.textY = 120;
  textXRange.value = "120";
  textYRange.value = "120";
  textPosVal.textContent = "120, 120";
  renderAll();
});

document.getElementById("btnClearText").addEventListener("click", () => {
  state.text = "";
  textInput.value = "";
  updateTextTabIndicator();
  renderAll();
});

// --- ローカルサーバー通信 ---
function appendLog(text) {
  const ts = new Date().toLocaleTimeString();
  logOutput.textContent = `[${ts}] ${text}\n` + logOutput.textContent;
}

function applyPreflightUI(data) {
  if (data.busy) return;
  const isMock = Boolean(data.mock);
  state.readerOk = Boolean(data.reader_ok);
  state.tagOk = Boolean(data.tag_ok);

  if (isMock && state.readerOk) {
    readerStatusBadge.textContent = "DEMO OK";
    readerStatusBadge.className = "status-pill pill-demo";
  } else {
    readerStatusBadge.textContent = state.readerOk ? "OK" : "NG";
    readerStatusBadge.className = `status-pill ${state.readerOk ? "pill-ok" : "pill-ng"}`;
  }
  readerStatusDetail.textContent = data.reader_detail || "";

  if (isMock && state.tagOk) {
    tagStatusBadge.textContent = "DEMO OK";
    tagStatusBadge.className = "status-pill pill-demo";
  } else if (state.tagOk) {
    tagStatusBadge.textContent = "OK";
    tagStatusBadge.className = "status-pill pill-ok";
  } else if (data.tag_status === "mute") {
    tagStatusBadge.textContent = "不安定";
    tagStatusBadge.className = "status-pill pill-warn";
  } else {
    tagStatusBadge.textContent = "NG";
    tagStatusBadge.className = "status-pill pill-ng";
  }
  tagStatusDetail.textContent = data.tag_detail || "";

  if (isMock && state.readerOk && state.tagOk) {
    preflightReadyBadge.textContent = "DEMO OK";
    preflightReadyBadge.className = "ready-pill ready-demo";
  } else if (state.readerOk && state.tagOk) {
    preflightReadyBadge.textContent = "転送できます";
    preflightReadyBadge.className = "ready-pill ready-ok";
  } else {
    preflightReadyBadge.textContent = "準備待ち";
    preflightReadyBadge.className = "ready-pill ready-ng";
  }
  updateTransferButtonState();
}

async function runPreflightCheck() {
  if (!state.localServerAvailable || state.transferring) return;
  try {
    const reader = encodeURIComponent(readerSelect.value || "");
    const res = await fetch(`/api/preflight?reader=${reader}`, { cache: "no-store" });
    if (!res.ok) return;
    const data = await res.json();
    applyPreflightUI(data);
  } catch {
    // 一時的なネットワーク断は無視
  }
}

function startPreflightPolling() {
  if (state.preflightTimer) clearInterval(state.preflightTimer);
  runPreflightCheck();
  state.preflightTimer = setInterval(runPreflightCheck, 1500);
}

async function refreshServerStatus() {
  try {
    const res = await fetch("/api/status", { cache: "no-store" });
    if (!res.ok) throw new Error("status error");
    const data = await res.json();
    state.localServerAvailable = true;
    serverModeBadge.textContent = "ローカル転送モード (接続済)";
    serverModeBadge.className = "mode-badge mode-local";
    webOnlyNotice.classList.add("hidden");
    localTransferArea.classList.remove("hidden");

    const prev = readerSelect.value;
    readerSelect.innerHTML = "";
    data.readers.forEach((r) => {
      const opt = document.createElement("option");
      opt.value = r.name;
      opt.textContent = r.recommended ? `${r.name} ★推奨` : r.name;
      readerSelect.appendChild(opt);
    });
    if (prev && data.readers.some((r) => r.name === prev)) {
      readerSelect.value = prev;
    }
    startPreflightPolling();
    updateTransferButtonState();
  } catch {
    state.localServerAvailable = false;
    state.readerOk = false;
    state.tagOk = false;
    if (state.preflightTimer) {
      clearInterval(state.preflightTimer);
      state.preflightTimer = null;
    }
    serverModeBadge.textContent = "Web編集モード（転送サーバー未接続）";
    serverModeBadge.className = "mode-badge mode-web";
    webOnlyNotice.classList.remove("hidden");
    localTransferArea.classList.add("hidden");
  }
}

document.getElementById("btnRefreshReaders").addEventListener("click", () => {
  refreshServerStatus();
  appendLog("NFCリーダー一覧を再取得しました。");
});

readerSelect.addEventListener("change", () => {
  runPreflightCheck();
  updateTransferButtonState();
});

btnProbe.addEventListener("click", async () => {
  const reader = readerSelect.value;
  if (!reader) return;
  hideErrorGuide();
  btnProbe.disabled = true;
  appendLog(`機器情報を確認中: ${reader}`);
  try {
    const res = await fetch("/api/probe", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reader }),
    });
    const data = await res.json();
    if (!res.ok) {
      appendLog(`確認エラー: ${data.error || "不明なエラー"}`);
      showErrorGuide(data.error_guide, data.error);
    } else {
      const lines = [
        `適合判定: ${data.compatible ? "OK (240x240・6色モデル)" : "不一致"}`,
        `応答長: ${data.length} bytes / SW: ${data.sw}`,
      ];
      if (data.error) lines.push(`詳細: ${data.error}`);
      (data.tlvs || []).forEach((t) => {
        const g = t.guard_match === true ? " [一致]" : t.guard_match === false ? " [不一致]" : "";
        lines.push(`  Tag ${t.tag} (${t.length}B): ${t.value}${g}`);
      });
      appendLog(lines.join("\n"));
      if (!data.compatible) {
        showErrorGuide(data.error_guide, data.error);
      }
    }
  } catch (err) {
    appendLog(`通信エラー: ${err}`);
    showErrorGuide(null, String(err));
  } finally {
    runPreflightCheck();
    updateTransferButtonState();
  }
});

// 確認モーダル表示
btnTransfer.addEventListener("click", () => {
  if (!state.latestColorIds) return;
  modalPreviewCtx.imageSmoothingEnabled = false;
  modalPreviewCtx.clearRect(0, 0, modalPreviewCanvas.width, modalPreviewCanvas.height);
  modalPreviewCtx.drawImage(previewCanvas, 0, 0, modalPreviewCanvas.width, modalPreviewCanvas.height);
  modalReaderName.textContent = readerSelect.value;
  modalQuantizeName.textContent = quantizeMode.options[quantizeMode.selectedIndex].textContent;
  confirmModal.classList.remove("hidden");
});

document.getElementById("btnModalCancel").addEventListener("click", () => {
  confirmModal.classList.add("hidden");
});

document.getElementById("btnModalConfirm").addEventListener("click", async () => {
  confirmModal.classList.add("hidden");
  if (!state.latestColorIds) return;

  hideErrorGuide();
  state.transferring = true;
  btnCancel.classList.remove("hidden");
  updateTransferButtonState();
  transferStateLabel.textContent = "転送開始中...";
  transferSpinner.classList.remove("hidden");
  progressCard.classList.remove("progress-refreshing", "progress-done");
  progressBar.style.width = "0%";
  transferPercent.textContent = "0%";
  appendLog(`転送開始: ${readerSelect.value}`);

  try {
    const res = await fetch("/api/transfer", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        reader: readerSelect.value,
        color_ids: Array.from(state.latestColorIds),
        transfer_profile: transferProfile ? transferProfile.value : "fast_retry_250",
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || "転送開始に失敗しました");
    }
    startPollingTransfer();
  } catch (err) {
    state.transferring = false;
    btnCancel.classList.add("hidden");
    transferSpinner.classList.add("hidden");
    transferStateLabel.textContent = "エラー";
    const errMsg = String(err.message || err);
    transferMessage.textContent = errMsg;
    appendLog(`転送エラー: ${errMsg}`);
    showErrorGuide(null, errMsg);
    runPreflightCheck();
    updateTransferButtonState();
  }
});

btnCancel.addEventListener("click", async () => {
  try {
    await fetch("/api/transfer/cancel", { method: "POST" });
    appendLog("転送中断を要求しました。");
  } catch {
    // ignore
  }
});

function startPollingTransfer() {
  if (state.pollTimer) clearInterval(state.pollTimer);
  state.pollTimer = setInterval(async () => {
    try {
      const res = await fetch("/api/transfer/status", { cache: "no-store" });
      const st = await res.json();
      const pct = st.total > 0 ? Math.min(100, Math.round((st.current / st.total) * 100)) : 0;
      progressBar.style.width = `${pct}%`;
      transferPercent.textContent = `${pct}%`;
      transferMessage.textContent = st.message || "";

      if (st.state === "running") {
        transferSpinner.classList.remove("hidden");
        if (pct >= 99) {
          transferStateLabel.textContent = "画像書き換え中（触らないでください）";
          progressCard.classList.add("progress-refreshing");
          progressCard.classList.remove("progress-done");
        } else {
          transferStateLabel.textContent = "転送中";
          progressCard.classList.remove("progress-refreshing", "progress-done");
        }
      } else {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
        state.transferring = false;
        btnCancel.classList.add("hidden");
        transferSpinner.classList.add("hidden");
        if (st.state === "done") {
          transferStateLabel.textContent = "書き換え完了";
          progressCard.classList.remove("progress-refreshing");
          progressCard.classList.add("progress-done");
          hideErrorGuide();
          appendLog(`転送完了: ${st.message}`);
        } else {
          transferStateLabel.textContent = "停止 / エラー";
          progressCard.classList.remove("progress-refreshing", "progress-done");
          appendLog(`転送停止: ${st.error || st.message}`);
          showErrorGuide(st.error_guide, st.error || st.message);
        }
        runPreflightCheck();
        updateTransferButtonState();
      }
    } catch {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
      state.transferring = false;
      btnCancel.classList.add("hidden");
      transferSpinner.classList.add("hidden");
      updateTransferButtonState();
    }
  }, 200);
}

// 初期表示
state.sourceImage = createSampleCanvas();
renderAll();
refreshServerStatus();

export type PreparedVisionImage = {
  dataUrl: string;
  width: number;
  height: number;
  originalWidth: number;
  originalHeight: number;
  bytes: number;
};

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error("Không đọc được ảnh"));
    image.src = src;
  });
}

function readAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("Không đọc được file ảnh"));
    reader.readAsDataURL(file);
  });
}

function estimateDataUrlBytes(dataUrl: string): number {
  const commaIndex = dataUrl.indexOf(",");
  const base64 = commaIndex >= 0 ? dataUrl.slice(commaIndex + 1) : dataUrl;
  return Math.floor((base64.length * 3) / 4);
}

function fitSize(width: number, height: number, maxEdge: number) {
  const largestEdge = Math.max(width, height);
  if (largestEdge <= maxEdge) {
    return { width, height };
  }

  const scale = maxEdge / largestEdge;
  return {
    width: Math.max(1, Math.round(width * scale)),
    height: Math.max(1, Math.round(height * scale)),
  };
}

export async function prepareVisionImage(
  file: File,
  options?: {
    maxEdge?: number;
    maxBytes?: number;
  },
): Promise<PreparedVisionImage> {
  const maxEdge = options?.maxEdge ?? 1024;
  const maxBytes = options?.maxBytes ?? 512 * 1024;
  const sourceDataUrl = await readAsDataUrl(file);
  const sourceImage = await loadImage(sourceDataUrl);

  let { width, height } = fitSize(sourceImage.width, sourceImage.height, maxEdge);
  let quality = 0.9;
  let output = "";

  const canvas = document.createElement("canvas");
  const rawContext = canvas.getContext("2d");

  if (!rawContext) {
    throw new Error("Trình duyệt không hỗ trợ canvas");
  }

  const context = rawContext;

  function render(nextWidth: number, nextHeight: number, nextQuality: number) {
    canvas.width = nextWidth;
    canvas.height = nextHeight;
    context.clearRect(0, 0, nextWidth, nextHeight);
    context.fillStyle = "#ffffff";
    context.fillRect(0, 0, nextWidth, nextHeight);
    context.drawImage(sourceImage, 0, 0, nextWidth, nextHeight);
    return canvas.toDataURL("image/jpeg", nextQuality);
  }

  output = render(width, height, quality);

  while (estimateDataUrlBytes(output) > maxBytes && quality > 0.45) {
    quality = Math.max(0.45, quality - 0.1);
    output = render(width, height, quality);
  }

  while (estimateDataUrlBytes(output) > maxBytes && Math.max(width, height) > 640) {
    width = Math.max(1, Math.round(width * 0.85));
    height = Math.max(1, Math.round(height * 0.85));
    output = render(width, height, quality);
  }

  return {
    dataUrl: output,
    width,
    height,
    originalWidth: sourceImage.width,
    originalHeight: sourceImage.height,
    bytes: estimateDataUrlBytes(output),
  };
}

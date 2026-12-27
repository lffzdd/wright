import type { Drawing } from "../../../picker/protocol";

/** Some browsers paint what is inside the drawing, such as its fonts and pictures, only a moment later. */
const SETTLE_MS = 100;

/** The drawing a page made of itself as a picture. An image runs no scripts and loads nothing from elsewhere. */
export async function pictureOf({ svg, width, height, scale }: Drawing): Promise<Blob | null> {
  const image = new Image(width, height);
  image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
  await image.decode();
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  const context = canvas.getContext("2d");
  if (!context) return null;
  context.drawImage(image, 0, 0, canvas.width, canvas.height);
  await new Promise((resolve) => { window.setTimeout(resolve, SETTLE_MS); });
  context.drawImage(image, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve) => { canvas.toBlob(resolve, "image/png"); });
}

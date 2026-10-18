import { REQUEST_FAILED } from "./refusals";

// A file read into a data URL the page can show: the API needs the handler's
// sign-in, which an image can't send for itself.
export function asDataUrl(file: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") resolve(reader.result);
      else reject(new Error(REQUEST_FAILED));
    };
    reader.onerror = () => {
      reject(reader.error ?? new Error(REQUEST_FAILED));
    };
    reader.readAsDataURL(file);
  });
}

// A file's bytes in base64, as the phone simulator takes them.
export async function base64Of(file: Blob): Promise<string> {
  const dataUrl = await asDataUrl(file);
  return dataUrl.slice(dataUrl.indexOf(",") + 1);
}

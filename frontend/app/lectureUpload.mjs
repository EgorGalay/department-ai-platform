export function isLecture(file) {
  const folders = file.webkitRelativePath?.split("/").slice(0, -1) || [];
  return !file.name.startsWith("~$") && /\.(docx?|pdf)$/i.test(file.name)
    && !folders.some((folder) => folder.toLowerCase() === "diploms");
}

export function lectureSubject(file, manualSubject) {
  const folders = file.webkitRelativePath?.split("/").slice(0, -1) || [];
  return (folders[1] || folders[0] || manualSubject).trim();
}

export async function uploadWithRetry(send, onWait, sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))) {
  let response = await send();
  for (let attempt = 0; attempt < 2 && response.status === 429; attempt++) {
    const seconds = Number(response.headers.get("Retry-After"));
    if (!Number.isInteger(seconds) || seconds < 1 || seconds > 30) break;
    onWait(seconds);
    await sleep(seconds * 1000);
    response = await send();
  }
  return response;
}

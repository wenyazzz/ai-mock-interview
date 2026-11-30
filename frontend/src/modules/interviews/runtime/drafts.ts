export interface AudioDraft {
  interviewId: string;
  questionId: string;
  attemptId: string;
  blob: Blob;
  durationMs: number;
  savedAt: number;
}

// Temporary recovery audio is separate from the user's long-term recording preference.
const retentionMs = 30 * 60_000;
async function database(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open("interview-audio-recovery", 1);
    request.onupgradeneeded = () =>
      request.result.createObjectStore("drafts", { keyPath: "interviewId" });
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

export async function saveAudioDraft(draft: AudioDraft): Promise<void> {
  const db = await database();
  try {
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction("drafts", "readwrite");
      tx.objectStore("drafts").put(draft);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
  } finally {
    db.close();
  }
}

export async function loadAudioDraft(
  interviewId: string,
): Promise<AudioDraft | null> {
  const db = await database();
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction("drafts", "readwrite");
      const store = tx.objectStore("drafts");
      const cursor = store.openCursor();
      cursor.onsuccess = () => {
        if (cursor.result) {
          if (Date.now() - cursor.result.value.savedAt > retentionMs)
            cursor.result.delete();
          cursor.result.continue();
        }
      };
      const request = store.get(interviewId);
      request.onsuccess = () => {
        const draft: AudioDraft | undefined = request.result;
        resolve(
          draft && Date.now() - draft.savedAt <= retentionMs ? draft : null,
        );
      };
      request.onerror = () => reject(request.error);
    });
  } finally {
    db.close();
  }
}

export async function clearAudioDraft(interviewId: string): Promise<void> {
  const db = await database();
  try {
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction("drafts", "readwrite");
      tx.objectStore("drafts").delete(interviewId);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
  } finally {
    db.close();
  }
}

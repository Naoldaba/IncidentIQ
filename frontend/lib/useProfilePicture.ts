"use client";

import { useCallback, useState } from "react";

import { API_BASE, ApiError } from "./api";

export function useProfilePicture(initialUrl: string | null, token: string | null) {
  const [picture, setPicture] = useState<string | null>(initialUrl);
  const [uploading, setUploading] = useState(false);

  const avatarSrc = picture
    ? picture.startsWith("http") ? picture : `${API_BASE}${picture}`
    : null;

  const upload = useCallback(async (file: File) => {
    if (!token) return;
    if (file.size > 4 * 1024 * 1024) throw new Error("File exceeds 4 MB limit.");
    if (!file.type.startsWith("image/")) throw new Error("Only image files are accepted.");

    const form = new FormData();
    form.append("file", file);

    setUploading(true);
    try {
      const res = await fetch(`${API_BASE}/api/auth/me/avatar`, {
        method: "PUT",
        headers: { Authorization: `Bearer ${token}` },
        body: form,
      });
      if (!res.ok) {
        const data = await res.json().catch(() => null);
        const msg = data?.detail ?? "Upload failed.";
        throw new ApiError(res.status, typeof msg === "string" ? msg : "Upload failed.");
      }
      const user = await res.json();
      setPicture(user.avatar_url);
    } finally {
      setUploading(false);
    }
  }, [token]);

  const remove = useCallback(async () => {
    if (!token) return;
    setUploading(true);
    try {
      await fetch(`${API_BASE}/api/auth/me/avatar`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      });
      setPicture(null);
    } finally {
      setUploading(false);
    }
  }, [token]);

  return { picture: avatarSrc, uploading, upload, remove };
}

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { ApiError, api, tokenStore, unwrap } from "@/api/client";
import type { Extraction } from "./model";

/** 案件の見積の操作。終わったら案件まわりの問い合わせ（一覧・比較・経過）を新しくする。 */
export function useQuoteActions(caseNo: string) {
  const qc = useQueryClient();
  const refresh = () => qc.invalidateQueries({ queryKey: ["case", caseNo] });
  const put = (x: Extraction) => qc.setQueryData(["case", caseNo, "quotes", x.key], x);

  const upload = useMutation({
    mutationFn: async (files: File[]) =>
      unwrap(
        await api.POST("/api/cases/{case_no}/documents", {
          params: { path: { case_no: caseNo } },
          body: { files: files as unknown as string[] },
          bodySerializer: () => {
            const fd = new FormData();
            for (const f of files) fd.append("files", f, f.name);
            return fd;
          },
        }),
      ),
    onSettled: refresh,
  });

  const edit = useMutation({
    mutationFn: async ({ key, edits }: { key: string; edits: { path: string; value: unknown }[] }) =>
      unwrap(
        await api.PATCH("/api/cases/{case_no}/quotes/{key}", {
          params: { path: { case_no: caseNo, key } },
          body: { edits },
        }),
      ),
    onSuccess: put,
  });

  const done = {
    onSuccess: (x: Extraction) => {
      put(x);
      void refresh();
    },
  };
  const path = { case_no: caseNo };
  const confirm = useMutation({
    mutationFn: async (key: string) =>
      unwrap(await api.POST("/api/cases/{case_no}/quotes/{key}/confirm", { params: { path: { ...path, key } } })),
    ...done,
  });
  const cancel = useMutation({
    mutationFn: async (key: string) =>
      unwrap(await api.POST("/api/cases/{case_no}/quotes/{key}/cancel", { params: { path: { ...path, key } } })),
    ...done,
  });
  const restore = useMutation({
    mutationFn: async (key: string) =>
      unwrap(await api.POST("/api/cases/{case_no}/quotes/{key}/restore", { params: { path: { ...path, key } } })),
    ...done,
  });

  return { upload, edit, confirm, cancel, restore };
}

async function fetchFile(url: string): Promise<Blob> {
  const t = tokenStore.get();
  const r = await fetch(url, { headers: t ? { Authorization: `Bearer ${t}` } : {} });
  if (!r.ok) throw new ApiError(r.status, "原本を開けませんでした");
  return r.blob();
}

/**
 * 原本のファイルを開く。PDF と画像は新しいタブで表示し、それ以外は保存する
 * （HTML の原本をこのサイトの中で開くと、原本の中のスクリプトが動きうるため保存に回す）。
 */
export async function openOriginal(doc: { id: number; filename: string; media_type: string }) {
  const viewable = doc.media_type === "application/pdf" || doc.media_type.startsWith("image/");
  const win = viewable ? window.open("", "_blank") : null;
  try {
    const blob = await fetchFile(`/api/documents/${doc.id}/file`);
    const url = URL.createObjectURL(new Blob([blob], { type: doc.media_type }));
    if (win) {
      win.location.href = url;
    } else {
      const a = document.createElement("a");
      a.href = url;
      a.download = doc.filename;
      a.click();
    }
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  } catch (e) {
    win?.close();
    throw e;
  }
}

/** スキャンの原本のページ画像（認証付きで取得して、画面の中だけで使う URL にする）。 */
export function usePageImage(documentId: number, page: number): string | null {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let url: string | null = null;
    let alive = true;
    void fetchFile(`/api/documents/${documentId}/pages/${page}`).then((b) => {
      if (!alive) return;
      url = URL.createObjectURL(b);
      setSrc(url);
    });
    return () => {
      alive = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [documentId, page]);
  return src;
}

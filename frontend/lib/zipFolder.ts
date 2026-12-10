import { zip, type AsyncZippable } from "fflate";

// 분석에 필요 없거나 비밀이 담긴 경로는 브라우저 밖으로 보내지 않는다 (서버의 제외 기준과 같게)
const SKIP_DIRS =
  /(^|\/)(node_modules|\.git|dist|build|\.next|\.nuxt|\.output|\.svelte-kit|out|target|coverage|vendor|__pycache__|\.venv|venv|\.gradle|Pods|__MACOSX|\.ssh|\.aws)\//;
const SKIP_FILES =
  /(^|\/)(\.env[^/]*|[^/]*\.env|\.npmrc|\.pypirc|\.netrc|id_rsa|id_ed25519|credentials\.json|secrets\.json)$|\.(pem|key|p12|pfx|jks|keystore|tfstate|tfvars)$/i;

export const keep = (path: string) => !SKIP_DIRS.test(path) && !SKIP_FILES.test(path);

/** 고른 폴더의 파일을 zip 하나로 묶는다. */
export async function zipFolder(files: File[]): Promise<Blob> {
  const entries: AsyncZippable = {};
  for (const file of files) {
    entries[file.webkitRelativePath || file.name] = new Uint8Array(await file.arrayBuffer());
  }
  const packed = await new Promise<Uint8Array>((resolve, reject) => {
    zip(entries, (error, data) => (error ? reject(error) : resolve(data)));
  });
  return new Blob([packed as Uint8Array<ArrayBuffer>], { type: "application/zip" });
}

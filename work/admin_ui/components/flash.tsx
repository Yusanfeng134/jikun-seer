import { cookies } from "next/headers";

export async function Flash() {
  const jar = await cookies();
  const msg = jar.get("jk_flash")?.value;
  if (!msg) return null;
  let text = msg;
  try {
    text = decodeURIComponent(msg);
  } catch {
    // keep raw
  }
  return (
    <div className="mb-4 flex items-start gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-2.5 text-sm text-emerald-700 dark:text-emerald-300">
      <span className="mt-0.5">✓</span>
      <span>{text}</span>
    </div>
  );
}

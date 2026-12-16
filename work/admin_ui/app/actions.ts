"use server";

import { revalidatePath } from "next/cache";
import { cookies } from "next/headers";

const API = process.env.ADMIN_API_BASE || "http://127.0.0.1:8765";

async function postForm(path: string, pairs: [string, string][]) {
  const body = new URLSearchParams();
  for (const [k, v] of pairs) body.append(k, v);
  try {
    const res = await fetch(`${API}${path}`, {
      method: "POST",
      headers: { "content-type": "application/x-www-form-urlencoded" },
      body: body.toString(),
      redirect: "manual",
      cache: "no-store",
    });
    return res.status;
  } catch {
    return 0;
  }
}

async function flash(msg: string) {
  try {
    const jar = await cookies();
    jar.set("jk_flash", msg, {
      path: "/",
      maxAge: 8,
      httpOnly: false,
      sameSite: "lax",
    });
  } catch {
    // cookie 不可写时忽略
  }
}

function s(fd: FormData, key: string) {
  return String(fd.get(key) || "").trim();
}

export async function saveAccountNoteAction(fd: FormData) {
  const uid = s(fd, "uid");
  if (!uid) return;
  const status = await postForm("/account_note", [
    ["uid", uid],
    ["tag", s(fd, "tag")],
    ["note", s(fd, "note")],
  ]);
  await flash(status >= 200 && status < 400 ? `已保存账号 ${uid} 的标签/备注` : "保存失败，请重试");
  revalidatePath("/accounts");
  revalidatePath(`/accounts/${uid}`);
}

export async function batchTagAction(fd: FormData) {
  const uids = fd.getAll("uid").map(String).filter(Boolean);
  const tag = s(fd, "tag");
  if (!uids.length) {
    await flash("请先勾选账号");
    revalidatePath("/accounts");
    return;
  }
  const pairs: [string, string][] = [
    ["tag", tag],
    ["ret", "/accounts"],
  ];
  for (const u of uids) pairs.push(["uid", u]);
  const status = await postForm("/accounts_batch", pairs);
  await flash(
    status >= 200 && status < 400
      ? `已为 ${uids.length} 个账号设置标签${tag ? `「${tag}」` : "（清除）"}`
      : "批量设置失败，请重试"
  );
  revalidatePath("/accounts");
}

export async function feedbackAction(fd: FormData) {
  const id = s(fd, "id");
  const action = s(fd, "do");
  if (!id || !action) return;
  const status = await postForm("/feedback", [
    ["action", action],
    ["id", id],
  ]);
  await flash(
    status >= 200 && status < 400
      ? action === "delete"
        ? "反馈已删除"
        : "反馈状态已更新"
      : "操作失败，请重试"
  );
  revalidatePath("/feedback");
}

export async function deleteLogAction(fd: FormData) {
  const f = s(fd, "f");
  if (!f) return;
  const status = await postForm("/del_log", [
    ["f", f],
    ["remote", s(fd, "remote")],
  ]);
  await flash(status >= 200 && status < 400 ? "日志删除操作已完成" : "删除失败，请重试");
  revalidatePath("/logs");
  revalidatePath("/board");
}

export async function releaseAction(fd: FormData) {
  const action = s(fd, "action");
  if (action !== "publish" && action !== "validate") return;
  const status = await postForm("/release", [
    ["action", action],
    ["version", s(fd, "version")],
    ["zip_path", s(fd, "zip_path")],
    ["notes", s(fd, "notes")],
  ]);
  await flash(
    status >= 200 && status < 400
      ? action === "publish"
        ? "已提交发布，请稍后刷新确认版本号"
        : "校验完成，结果已更新在页面校验报告中"
      : "操作失败，请检查更新包路径"
  );
  revalidatePath("/release");
}

export async function distAction(fd: FormData) {
  const action = s(fd, "action");
  if (!action) return;
  const pairs: [string, string][] = [["action", action]];
  for (const k of [
    "code",
    "name",
    "contact",
    "owner_uid",
    "rate_new",
    "rate_active",
    "note",
    "orig",
    "amount",
    "price_new",
    "price_active",
    "active_min_games",
    "min_games",
    "mid_per_code",
    "delay_days",
    "daily_cap",
    "min_3v3",
    "min_6v6",
  ]) {
    const v = s(fd, k);
    if (v) pairs.push([k, v]);
  }
  const status = await postForm("/dist", pairs);
  const labels: Record<string, string> = {
    add: "推广人已添加",
    edit: "推广人信息已更新",
    pay: "结算记录已保存",
    cfg: "奖励规则已保存",
    del: "推广人已删除",
  };
  await flash(status >= 200 && status < 400 ? labels[action] || "操作已完成" : "操作失败，请重试");
  revalidatePath("/dist");
  revalidatePath("/risk");
}

export async function saveConfigAction(fd: FormData) {
  const keys = [
    "endpoint",
    "bucket",
    "ak_id",
    "port",
    "auto_sync_min",
    "alert_sync_min",
    "alert_reject",
    "alert_abnormal_pct",
    "alert_reject_pct",
    "log_keep_days",
    "log_keep_count",
    "alert_webhook",
    "alert_webhook_tpl",
  ];
  const pairs: [string, string][] = [];
  for (const k of keys) {
    const v = s(fd, k);
    if (k === "ak_id" && !v) continue;
    if (fd.has(k)) pairs.push([k, v]);
  }
  const secret = s(fd, "ak_secret");
  if (secret) pairs.push(["ak_secret", secret]);
  const token = s(fd, "admin_token");
  if (token) pairs.push(["admin_token", token]);
  const status = await postForm("/config", pairs);
  await flash(status >= 200 && status < 400 ? "配置已保存" : "配置保存失败，请重试");
  revalidatePath("/config");
}

export async function batchAction(fd: FormData) {
  const action = s(fd, "action");
  const pairs: [string, string][] = [["action", action]];
  for (const k of ["name", "version", "goal", "started", "pass", "note", "id"]) {
    const v = s(fd, k);
    if (v) pairs.push([k, v]);
  }
  const status = await postForm("/batch", pairs);
  const labels: Record<string, string> = {
    add: "测试批次已创建",
    close: "批次状态已切换",
    delete: "批次已删除",
  };
  await flash(status >= 200 && status < 400 ? labels[action] || "操作已完成" : "操作失败，请重试");
  revalidatePath("/batch");
}

export async function restoreBackupAction(fd: FormData) {
  const file = fd.get("file");
  if (!(file instanceof File) || file.size === 0) return;
  const out = new FormData();
  out.set("file", file, file.name);
  let ok = false;
  try {
    const res = await fetch(`${API}/restore`, {
      method: "POST",
      body: out,
      redirect: "manual",
      cache: "no-store",
    });
    ok = res.status >= 200 && res.status < 400;
  } catch {
    ok = false;
  }
  await flash(ok ? "备份恢复已提交" : "备份恢复失败，请确认文件");
  revalidatePath("/backup");
}

export async function riskOverrideAction(fd: FormData) {
  const uid = s(fd, "uid");
  const action = s(fd, "do");
  const note = s(fd, "note");
  if (!uid || !action) return;
  const status = await postForm("/risk_override", [
    ["uid", uid],
    ["action", action],
    ["note", note],
  ]);
  await flash(
    status >= 200 && status < 400
      ? action === "allow"
        ? "已标记为允许测试（仅后台，不解除服务器限制）"
        : "已取消允许测试"
      : "操作失败，请重试"
  );
  revalidatePath("/accounts");
  revalidatePath(`/accounts/${uid}`);
  revalidatePath("/risk");
}

export async function envOverrideAction(fd: FormData) {
  const envId = s(fd, "env_id");
  const action = s(fd, "do");
  const note = s(fd, "note");
  if (!envId || !action) return;
  const status = await postForm("/env_override", [
    ["env_id", envId],
    ["action", action],
    ["note", note],
  ]);
  await flash(
    status >= 200 && status < 400
      ? action === "allow"
        ? "环境已允许测试（仅后台/预检标记）"
        : action === "clean"
          ? "环境已人工标记干净"
          : "已取消环境人工覆盖"
      : "操作失败，请重试"
  );
  revalidatePath("/environments");
}

export async function cooldownClearAction(fd: FormData) {
  const uid = s(fd, "uid");
  const action = s(fd, "do");
  const note = s(fd, "note");
  if (!uid || !action) return;
  const status = await postForm("/cooldown_clear", [
    ["uid", uid],
    ["action", action],
    ["note", note],
  ]);
  await flash(
    status >= 200 && status < 400
      ? action === "clear"
        ? "后台已解除并发布；客户端 v1.9.6+ 生效（v1.9.5 仍按本地冷却拦截）"
        : "已撤销解除冷却记录"
      : "操作失败，请重试"
  );
  revalidatePath("/cooldowns");
}

export async function syncNowAction() {
  try {
    const res = await fetch(`${API}/api/admin/sync`, {
      method: "POST",
      cache: "no-store",
    });
    if (res.ok) {
      const data = (await res.json()) as { ok?: boolean; msg?: string };
      await flash(data.msg || "同步完成");
    } else {
      await flash(`同步失败（HTTP ${res.status}）`);
    }
  } catch {
    await flash("同步失败，请确认后台 API 服务已启动");
  }
  revalidatePath("/", "layout");
}

export async function riskAction(fd: FormData) {
  const action = s(fd, "action");
  if (!action) return;
  const pairs: [string, string][] = [["action", action]];
  if (action === "cfg") {
    for (const k of ["min_games", "mid_per_code", "delay_days", "daily_cap"]) {
      pairs.push([k, s(fd, k)]);
    }
  } else if (action === "exclude") {
    pairs.push(["exclude", String(fd.get("exclude") || "")]);
  }
  const status = await postForm("/risk", pairs);
  await flash(
    status >= 200 && status < 400
      ? action === "cfg"
        ? "风控参数已保存"
        : "排除名单已更新"
      : "操作失败，请重试"
  );
  revalidatePath("/risk");
  revalidatePath("/dist");
}

export async function usersAction(fd: FormData) {
  const action = s(fd, "action");
  if (!action) return;
  const pairs: [string, string][] = [["action", action]];
  for (const k of ["user", "password", "role"]) {
    const v = s(fd, k);
    if (v) pairs.push([k, v]);
  }
  const status = await postForm("/users", pairs);
  const labels: Record<string, string> = {
    toggle: "登录鉴权开关已切换",
    add: "后台账号已添加",
    del: "后台账号已删除",
    pw: "密码已更新",
  };
  await flash(
    status >= 200 && status < 400
      ? labels[action] || "操作已完成"
      : "操作失败，请重试"
  );
  revalidatePath("/users");
}

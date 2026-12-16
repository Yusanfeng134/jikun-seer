/*
 * 赛尔号客户端收发包捕获（IL2CPP 托管层 hook）
 *
 * 为什么不用 ws2_32 recv/WSARecv：IL2CPP 在初始化时就把 P/Invoke 目标地址缓存了，
 * 事后 hook 导出函数对已缓存的调用点无效——这正是历史 4 次 hook 失败的最可能原因。
 * 所以这里改为 hook IL2CPP 托管方法 System.Net.Sockets.Socket.BeginReceive/EndReceive
 * 与 BeginSend/Send，通过 GameAssembly.dll 导出的 il2cpp_* API 解析方法地址。
 *
 * 数据格式（追加写入，交给 run_capture.py 落盘）：
 *   - 每批通过 send({t:"data", dir:"C"|"S", hex:"..."}) 回传
 *   - 诊断通过 send({t:"log"|"err", msg:"..."})
 */

'use strict';

const GA = 'GameAssembly.dll';

function findExport(name) {
    try {
        const mod = Process.findModuleByName(GA);
        if (!mod) return null;
        return mod.findExportByName(name);
    } catch (e) {
        try { return Module.getExportByName(GA, name); } catch (e2) { return null; }
    }
}

const sendLog = (msg) => send({ t: 'log', msg: String(msg) });
const sendErr = (msg) => send({ t: 'err', msg: String(msg) });

// ---------- 解析 il2cpp API ----------
const api = {};
const API_SIGS = {
    il2cpp_domain_get: ['pointer', []],
    il2cpp_domain_assembly_open: ['pointer', ['pointer', 'pointer']],
    il2cpp_assembly_get_image: ['pointer', ['pointer']],
    il2cpp_class_from_name: ['pointer', ['pointer', 'pointer', 'pointer']],
    il2cpp_class_get_method_from_name: ['pointer', ['pointer', 'pointer', 'int']],
    il2cpp_class_get_methods: ['pointer', ['pointer', 'pointer']],
    il2cpp_method_get_name: ['pointer', ['pointer']],
    il2cpp_method_get_param_count: ['uint32', ['pointer']],
    il2cpp_offset_of_array_bounds_in_array_object_header: ['int32', []],
    il2cpp_offset_of_array_length_in_array_object_header: ['int32', []],
    il2cpp_array_object_header_size: ['int32', []],
    il2cpp_array_length: ['uint32', ['pointer']],
};

let missing = [];
for (const name in API_SIGS) {
    const p = findExport(name);
    if (!p) { missing.push(name); continue; }
    api[name] = new NativeFunction(p, API_SIGS[name][0], API_SIGS[name][1]);
}
if (missing.length) {
    sendErr('缺少 il2cpp 导出: ' + missing.join(','));
}

// 计算 byte[] 的数据起始偏移
let ARRAY_DATA_OFF = 0;
try {
    const boundsOff = api.il2cpp_offset_of_array_bounds_in_array_object_header();
    const lenOff = api.il2cpp_offset_of_array_length_in_array_object_header();
    ARRAY_DATA_OFF = Math.max(boundsOff, lenOff) + Process.pointerSize;
    sendLog('array header: bounds=' + boundsOff + ' length=' + lenOff +
            ' dataOff=' + ARRAY_DATA_OFF);
} catch (e) {
    ARRAY_DATA_OFF = Process.pointerSize === 8 ? 0x20 : 0x10;
    sendLog('array 偏移回退为 ' + ARRAY_DATA_OFF);
}

function cstr(p) {
    try { return p.readUtf8String(); } catch (e) { return null; }
}

function resolveClass(ns, name, asmCandidates) {
    const domain = api.il2cpp_domain_get();
    if (domain.isNull()) { sendErr('il2cpp_domain_get 返回 null'); return null; }
    for (const asmName of asmCandidates) {
        const asmPtr = Memory.allocUtf8String(asmName);
        const asm = api.il2cpp_domain_assembly_open(domain, asmPtr);
        if (asm.isNull()) continue;
        const img = api.il2cpp_assembly_get_image(asm);
        if (img.isNull()) continue;
        const cls = api.il2cpp_class_from_name(
            img, Memory.allocUtf8String(ns), Memory.allocUtf8String(name));
        if (!cls.isNull()) {
            sendLog('类 ' + ns + '.' + name + ' 来自程序集 ' + asmName);
            return cls;
        }
    }
    return null;
}

// Il2CppMethodInfo::methodPointer 是第一个字段
function methodPointer(methodInfo) {
    return methodInfo.readPointer();
}

function findMethod(cls, name, paramCount) {
    const it = Memory.alloc(Process.pointerSize);
    let m = api.il2cpp_class_get_methods(cls, it);
    while (!m.isNull()) {
        const nm = cstr(api.il2cpp_method_get_name(m));
        const pc = api.il2cpp_method_get_param_count(m);
        if (nm === name && (paramCount === undefined || pc === paramCount)) {
            return { method: m, name: nm, params: pc };
        }
        m = api.il2cpp_class_get_methods(cls, it);
    }
    return null;
}

// ---------- 数据上报 ----------
function emit(dir, bytes) {
    if (!bytes || bytes.length === 0) return;
    send({ t: 'data', dir: dir, hex: bytes });
}

function readManagedArray(arrPtr, offset, length) {
    if (arrPtr.isNull() || length <= 0) return null;
    try {
        return arrPtr.add(ARRAY_DATA_OFF + offset).readByteArray(length);
    } catch (e) {
        return null;
    }
}

let hooked = { recv: 0, send: 0 };
let pendingRecv = null;   // {arr, offset, size}

function hookSocket() {
    const cls = resolveClass('System.Net.Sockets', 'Socket', ['System', 'mscorlib', 'System.Net']);
    if (!cls) { sendErr('找不到 System.Net.Sockets.Socket'); return; }

    // BeginReceive(byte[] buffer, int offset, int size, SocketFlags, AsyncCallback, object)
    const beginRecv = findMethod(cls, 'BeginReceive', 6);
    if (beginRecv) {
        const ptr = methodPointer(beginRecv.method);
        if (!ptr.isNull()) {
            Interceptor.attach(ptr, {
                onEnter(args) {
                    pendingRecv = { arr: args[1], offset: args[2].toInt32(), size: args[3].toInt32() };
                }
            });
            hooked.recv++;
            sendLog('hooked BeginReceive @' + ptr);
        } else {
            sendErr('BeginReceive methodPointer 为空');
        }
    } else {
        sendErr('未找到 BeginReceive(6 参数)');
    }

    // EndReceive(IAsyncResult) -> int
    let endRecv = findMethod(cls, 'EndReceive', 1);
    if (!endRecv) endRecv = findMethod(cls, 'EndReceive', 2);
    if (endRecv) {
        const ptr = methodPointer(endRecv.method);
        if (!ptr.isNull()) {
            Interceptor.attach(ptr, {
                onLeave(retval) {
                    const n = retval.toInt32();
                    if (n > 0 && pendingRecv) {
                        const data = readManagedArray(pendingRecv.arr, pendingRecv.offset, n);
                        emit('S', data);
                    }
                    pendingRecv = null;
                }
            });
            hooked.recv++;
            sendLog('hooked EndReceive @' + ptr);
        } else {
            sendErr('EndReceive methodPointer 为空');
        }
    } else {
        sendErr('未找到 EndReceive');
    }

    // BeginSend(byte[] buffer, int offset, int size, SocketFlags, AsyncCallback, object)
    const beginSend = findMethod(cls, 'BeginSend', 6);
    if (beginSend) {
        const ptr = methodPointer(beginSend.method);
        if (!ptr.isNull()) {
            Interceptor.attach(ptr, {
                onEnter(args) {
                    const arr = args[1];
                    const off = args[2].toInt32();
                    const size = args[3].toInt32();
                    emit('C', readManagedArray(arr, off, size));
                }
            });
            hooked.send++;
            sendLog('hooked BeginSend @' + ptr);
        } else {
            sendErr('BeginSend methodPointer 为空');
        }
    } else {
        sendLog('未找到 BeginSend(6 参数)，尝试 Send');
    }

    // Send(byte[] buffer, int offset, int size, SocketFlags) -> int
    const sendM = findMethod(cls, 'Send', 4);
    if (sendM) {
        const ptr = methodPointer(sendM.method);
        if (!ptr.isNull()) {
            Interceptor.attach(ptr, {
                onEnter(args) {
                    const arr = args[1];
                    const off = args[2].toInt32();
                    const size = args[3].toInt32();
                    if (size > 0) emit('C', readManagedArray(arr, off, size));
                }
            });
            hooked.send++;
            sendLog('hooked Send @' + ptr);
        }
    }
}

// ---------- ws2_32 兜底探测（只统计次数，用来判断流量是否绕过托管层） ----------
let wsaCalls = { recv: 0, WSARecv: 0, send: 0, WSASend: 0 };
function probeWsa() {
    ['recv', 'WSARecv', 'send', 'WSASend'].forEach((fn) => {
        try {
            const p = Module.getExportByName('ws2_32.dll', fn);
            if (!p) return;
            Interceptor.attach(p, { onEnter() { wsaCalls[fn]++; } });
        } catch (e) { /* ignore */ }
    });
    sendLog('ws2_32 探测已安装（仅计数）');
}

function stats() {
    sendLog('stats hooked=' + JSON.stringify(hooked) + ' wsa=' + JSON.stringify(wsaCalls));
}

// 进程刚启动时 GameAssembly 可能还没加载、il2cpp 还没初始化，所以重试到成功为止。
let attempt = 0;
function tryInit() {
    attempt++;
    let mod = null;
    try { mod = Process.findModuleByName(GA); } catch (e) { mod = null; }
    if (!mod) {
        if (attempt % 10 === 1) sendLog('等待 ' + GA + ' 加载…(第 ' + attempt + ' 次)');
        return setTimeout(tryInit, 1000);
    }
    if (hooked.recv > 0 || hooked.send > 0) {
        sendLog('已完成 hook（重试阶段跳过）');
        return;
    }
    try {
        hookSocket();
        if (hooked.recv === 0 && hooked.send === 0) {
            if (attempt < 60) return setTimeout(tryInit, 1000);
        } else {
            probeWsa();
        }
        sendLog('初始化完成（第 ' + attempt + ' 次）');
    } catch (e) {
        sendErr('初始化异常(第 ' + attempt + ' 次): ' + e.message);
        if (attempt < 60) return setTimeout(tryInit, 1000);
    }
}

setTimeout(tryInit, 0);

// 定时回报统计，方便判断"有没有流量"
setInterval(stats, 5000);

rpc.exports = {
    stats() { return { hooked: hooked, wsa: wsaCalls }; },
};

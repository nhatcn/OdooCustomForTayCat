/** @odoo-module **/

import { reactive } from "@odoo/owl";
import { registry } from "@web/core/registry";

const ALERT_PREFS_KEY = "taycat_pack_alert_prefs_v1";

function loadAlertPrefs() {
    try {
        const raw = localStorage.getItem(ALERT_PREFS_KEY);
        if (raw) {
            const parsed = JSON.parse(raw);
            return {
                pushEnabled: parsed.pushEnabled !== false,
                voiceEnabled: parsed.voiceEnabled !== false,
            };
        }
    } catch {
        // ignore storage errors
    }
    return { pushEnabled: true, voiceEnabled: true };
}

function saveAlertPrefs(prefs) {
    try {
        localStorage.setItem(ALERT_PREFS_KEY, JSON.stringify(prefs));
    } catch {
        // ignore storage errors
    }
}

let _sharedAudioCtx = null;

function ensureAudioCtx() {
    try {
        const Ctx = window.AudioContext || window.webkitAudioContext;
        if (!Ctx) return null;
        if (!_sharedAudioCtx) {
            _sharedAudioCtx = new Ctx();
        }
        if (_sharedAudioCtx.state === "suspended") {
            _sharedAudioCtx.resume().catch(() => {});
        }
        return _sharedAudioCtx;
    } catch {
        return null;
    }
}

function playBeep(urgent = false) {
    try {
        const ctx = ensureAudioCtx();
        if (!ctx) return;
        const now = ctx.currentTime;
        const freqs = urgent ? [980, 740, 1080] : [880, 780];
        freqs.forEach((freq, idx) => {
            const offset = idx * 0.16;
            const osc = ctx.createOscillator();
            const gain = ctx.createGain();
            osc.connect(gain);
            gain.connect(ctx.destination);
            osc.type = urgent ? "triangle" : "sine";
            osc.frequency.value = freq;
            gain.gain.setValueAtTime(urgent ? 0.24 : 0.2, now + offset);
            gain.gain.exponentialRampToValueAtTime(0.01, now + offset + 0.13);
            osc.start(now + offset);
            osc.stop(now + offset + 0.14);
        });
    } catch {
        // ignore audio restriction errors
    }
}

function pickVietnameseVoice() {
    try {
        const voices = window.speechSynthesis?.getVoices?.() || [];
        return (
            voices.find((v) => /^vi([-_]|$)/i.test(v.lang)) ||
            voices.find((v) => /viet/i.test(v.name || "")) ||
            null
        );
    } catch {
        return null;
    }
}

export const packingAlertService = {
    dependencies: ["orm", "notification", "action"],

    start(env, { orm, notification, action }) {
        const prefs = loadAlertPrefs();
        const state = reactive({
            pushEnabled: prefs.pushEnabled,
            voiceEnabled: prefs.voiceEnabled,
            notifPermission:
                typeof window !== "undefined" && "Notification" in window
                    ? Notification.permission
                    : "unsupported",
            allowed: null,
        });

        let userId = null;
        let initialized = false;
        let lastNotifCheck = Date.now();
        const knownOrderIds = new Set();
        const knownNotifIds = new Set();
        const speechQueue = [];
        let speaking = false;
        let activeUtterance = null;
        let timer = null;
        let polling = false;

        // Pre-warm voices list (Chrome/Safari load asynchronously)
        if (typeof window !== "undefined" && "speechSynthesis" in window) {
            try {
                window.speechSynthesis.getVoices();
                if (window.speechSynthesis.addEventListener) {
                    window.speechSynthesis.addEventListener("voiceschanged", () => {
                        window.speechSynthesis.getVoices();
                    });
                }
            } catch {
                // ignore
            }
        }

        function drainSpeechQueue() {
            if (speaking || !speechQueue.length) return;
            const synth = window.speechSynthesis;
            if (!synth) return;
            const text = speechQueue.shift();
            try {
                synth.resume?.();
                const utter = new SpeechSynthesisUtterance(text);
                utter.lang = "vi-VN";
                utter.rate = 1.0;
                utter.pitch = 1.0;
                const voice = pickVietnameseVoice();
                if (voice) utter.voice = voice;
                activeUtterance = utter;
                speaking = true;
                const done = () => {
                    speaking = false;
                    activeUtterance = null;
                    setTimeout(drainSpeechQueue, 180);
                };
                utter.onend = done;
                utter.onerror = done;
                synth.speak(utter);
            } catch {
                speaking = false;
                activeUtterance = null;
            }
        }

        function speakText(text, immediate = false) {
            if (!state.voiceEnabled || !text) return;
            if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
            const clean = String(text).replace(/\s+/g, " ").trim();
            if (!clean) return;
            if (speechQueue.length >= 3) {
                speechQueue.shift();
            }
            speechQueue.push(clean);
            if (immediate) {
                drainSpeechQueue();
            } else {
                drainSpeechQueue();
            }
        }

        function sendBrowserPush(title, body, tag) {
            if (!state.pushEnabled) return;
            if (typeof window === "undefined" || !("Notification" in window)) return;
            if (Notification.permission !== "granted") return;
            try {
                const notif = new Notification(title || "Đóng hàng Tây Cát", {
                    body: body || "",
                    tag: tag || undefined,
                    icon: "/web/image/res.company/1/logo",
                    renotify: Boolean(tag),
                });
                notif.onclick = () => {
                    try {
                        window.focus();
                    } catch {
                        // ignore
                    }
                    action.doAction("ngminhat_taycat_packing.action_ngminhat_taycat_packing_board");
                    notif.close();
                };
            } catch {
                // ignore
            }
        }

        function triggerAlert({ title, message, speechText, type = "info", sticky = false, urgent = false, tag = "" }) {
            if (state.voiceEnabled) {
                playBeep(urgent);
                if (speechText || message) {
                    setTimeout(() => speakText(speechText || message), urgent ? 420 : 280);
                }
            }
            sendBrowserPush(title, message, tag);
            notification.add(message, { type, sticky });
        }

        async function poll() {
            if (polling || state.allowed === false) return;
            polling = true;
            try {
                const res = await orm.silent.call(
                    "ngminhat.taycat.pack.notification",
                    "get_alert_poll_state",
                    [lastNotifCheck - 60000]
                );
                if (!res || !res.allowed) {
                    state.allowed = false;
                    if (timer) {
                        clearInterval(timer);
                        timer = null;
                    }
                    return;
                }
                state.allowed = true;
                userId = res.user_id;

                const openOrders = Array.isArray(res.open_orders) ? res.open_orders : [];
                const notifs = Array.isArray(res.notifications) ? res.notifications : [];

                if (!initialized) {
                    openOrders.forEach((o) => knownOrderIds.add(o.id));
                    notifs.forEach((n) => knownNotifIds.add(n.id));
                    initialized = true;
                    return;
                }

                // 1. New open orders
                const added = openOrders.filter((o) => !knownOrderIds.has(o.id));
                openOrders.forEach((o) => knownOrderIds.add(o.id));
                let shouldRefreshBoard = false;

                if (added.length) {
                    shouldRefreshBoard = true;
                    if (added.length === 1) {
                        const o = added[0];
                        const cust = o.customer || "Khách lẻ";
                        triggerAlert({
                            title: "Đơn đóng hàng mới",
                            message: `Đơn mới: ${cust} (${o.name})`,
                            speechText: `Có đơn hàng mới từ ${cust}`,
                            type: "info",
                            sticky: false,
                            urgent: false,
                            tag: `tc-new-${o.id}`,
                        });
                    } else {
                        triggerAlert({
                            title: "Đơn đóng hàng mới",
                            message: `Có ${added.length} đơn đóng hàng mới!`,
                            speechText: `Có ${added.length} đơn đóng hàng mới`,
                            type: "info",
                            sticky: false,
                            urgent: false,
                            tag: "tc-new-batch",
                        });
                    }
                }

                // 2. Notifications (order_updated, reminder, test_broadcast)
                const fresh = notifs.filter((n) => !knownNotifIds.has(n.id));
                for (const n of fresh) {
                    knownNotifIds.add(n.id);
                    if (n.type === "test_broadcast") {
                        triggerAlert({
                            title: "Kiểm tra thông báo Đóng hàng",
                            message: n.message,
                            speechText: n.message,
                            type: "info",
                            sticky: true,
                            urgent: true,
                            tag: `tc-test-${n.id}`,
                        });
                    } else if (n.type === "order_updated") {
                        shouldRefreshBoard = true;
                        triggerAlert({
                            title: "Đơn Odoo vừa cập nhật!",
                            message: n.message,
                            speechText: `Chú ý, ${n.message}`,
                            type: "warning",
                            sticky: true,
                            urgent: true,
                            tag: `tc-upd-${n.id}`,
                        });
                    } else if (n.manager_id !== userId) {
                        shouldRefreshBoard = true;
                        triggerAlert({
                            title: "Nhắc nhở đóng hàng",
                            message: n.message,
                            speechText: n.message,
                            type: "warning",
                            sticky: true,
                            urgent: true,
                            tag: `tc-notif-${n.id}`,
                        });
                    }
                }

                if (notifs.length) {
                    lastNotifCheck = Date.now();
                }
                if (shouldRefreshBoard) {
                    env.bus.trigger("TAYCAT_PACK:ALERT_REFRESH");
                }
            } catch {
                // ignore transient network glitches
            } finally {
                polling = false;
            }
        }

        async function togglePush() {
            if (typeof window === "undefined" || !("Notification" in window)) {
                notification.add("Trình duyệt này không hỗ trợ thông báo đẩy.", { type: "warning" });
                return;
            }
            ensureAudioCtx();
            if (!state.pushEnabled) {
                if (Notification.permission === "default") {
                    try {
                        const perm = await Notification.requestPermission();
                        state.notifPermission = perm;
                        if (perm !== "granted") {
                            notification.add("Bạn chưa cấp quyền thông báo cho trình duyệt.", { type: "warning" });
                            return;
                        }
                    } catch {
                        return;
                    }
                } else if (Notification.permission === "denied") {
                    state.notifPermission = "denied";
                    notification.add(
                        "Trình duyệt đang chặn thông báo — vui lòng mở quyền ở biểu tượng ổ khóa trên thanh địa chỉ.",
                        { type: "warning", sticky: true }
                    );
                    return;
                }
                state.pushEnabled = true;
                saveAlertPrefs({ pushEnabled: state.pushEnabled, voiceEnabled: state.voiceEnabled });
                sendBrowserPush(
                    "Đóng hàng Tây Cát",
                    "Đã bật thông báo đẩy trên toàn hệ thống Odoo.",
                    "tc-pack-test"
                );
                notification.add("Đã bật thông báo đẩy (chạy trên mọi màn hình Odoo).", { type: "success" });
            } else {
                state.pushEnabled = false;
                saveAlertPrefs({ pushEnabled: state.pushEnabled, voiceEnabled: state.voiceEnabled });
                notification.add("Đã tắt thông báo đẩy.", { type: "info" });
            }
        }

        function toggleVoice() {
            state.voiceEnabled = !state.voiceEnabled;
            saveAlertPrefs({ pushEnabled: state.pushEnabled, voiceEnabled: state.voiceEnabled });
            if (state.voiceEnabled) {
                ensureAudioCtx();
                playBeep(false);
                // Immediate call directly inside user gesture so Safari/iOS unlocks TTS!
                speakText("Đã bật âm thanh đọc thông báo đóng hàng", true);
                notification.add("Đã bật âm thanh đọc (chạy trên mọi màn hình Odoo).", { type: "success" });
            } else {
                speechQueue.length = 0;
                try {
                    window.speechSynthesis?.cancel?.();
                } catch {
                    // ignore
                }
                notification.add("Đã tắt âm thanh đọc thông báo.", { type: "info" });
            }
        }

        async function triggerPollSoon() {
            await poll();
        }

        // Start global polling after initial Odoo webclient load settles
        setTimeout(() => {
            poll();
            timer = setInterval(poll, 10000);
        }, 2500);

        return {
            state,
            togglePush,
            toggleVoice,
            triggerPollSoon,
            playBeep,
            speakText,
        };
    },
};

registry.category("services").add("ngminhat_taycat_packing_alerts", packingAlertService);

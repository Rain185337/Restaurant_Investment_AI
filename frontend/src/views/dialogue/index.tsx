import { useCallback, useEffect, useRef, useState, type JSX } from "react";
import { ApiError, api } from "@/api/client";
import Banner from "@/components/ui/Banner";
import { useToast } from "@/components/ui/ToastProvider";
import { useWorkspace } from "@/store/workspace";
import type {
  EvaluateResponse,
  GeneratedPlanPayload,
  SessionMessageResponse,
  SessionSnapshot,
  SlotView,
} from "@/types/api";
import ChatPanel from "./ChatPanel";
import HeroIntro from "./HeroIntro";
import PlanPreview from "./PlanPreview";
import ProfilePanel from "./ProfilePanel";
import { DEMO_SENTENCE_FALLBACK } from "./helpers";
import "./dialogue.css";

const DEFAULT_MODE_TEXT = "规则抽取模式";

function describeError(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

function isSessionGone(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

/**
 * 01 对话开户：首屏 Hero（呼吸光场 + 换词药丸 + 命令 Dock + 3 示例芯片 + 5 步流程预览）
 * → 首次发送后平滑收拢为左右双栏工作台（对话流 + 需求画像 / 确认门禁）
 * → 「生成方案」写入 workspace 并展示精简测算快览。
 * 所有抽取、确认门禁与测算均交由 `/api/v1/sessions/*` 与 `/api/v1/calc/evaluate`，前端不做财务计算。
 */
export default function DialogueView(): JSX.Element {
  const { state, dispatch } = useWorkspace();
  const { toast } = useToast();

  const session = state.session;
  const demoSentence = state.meta?.demo_sentence || DEMO_SENTENCE_FALLBACK;

  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [defaultsBusy, setDefaultsBusy] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [quickBusy, setQuickBusy] = useState(false);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [flashField, setFlashField] = useState<string | null>(null);

  const inputRef = useRef<HTMLInputElement | null>(null);
  const resultRef = useRef<HTMLElement | null>(null);

  const busy = sending || defaultsBusy || resetting || generating || quickBusy;
  const messages = session?.messages ?? [];
  const workbenchOpen = messages.length > 0;
  const compactHero = workbenchOpen || state.generated;
  const canGenerate = Boolean(session?.can_generate);
  const modeText = session?.llm_mode_text || state.meta?.llm_mode_text || DEFAULT_MODE_TEXT;

  // 确认成功后槽位绿环微闪（1.1s，与原型一致）
  useEffect(() => {
    if (!flashField) return undefined;
    const timer = window.setTimeout(() => setFlashField(null), 1100);
    return () => window.clearTimeout(timer);
  }, [flashField]);

  const scrollToResult = useCallback(() => {
    const node = resultRef.current;
    if (!node || typeof node.scrollIntoView !== "function") return;
    const reduced =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    node.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "start" });
  }, []);

  const sendMessage = useCallback(
    async (raw: string, options: { clearInput?: boolean } = {}) => {
      const text = raw.trim();
      if (!text || sending) return;
      setError(null);
      setSending(true);
      try {
        let sessionId = session?.session_id ?? null;
        if (!sessionId) {
          const created = await api.post<SessionSnapshot>("/sessions", {});
          dispatch({ type: "SET_SESSION", session: created });
          sessionId = created.session_id;
        }
        let response: SessionMessageResponse;
        try {
          response = await api.post<SessionMessageResponse>(`/sessions/${sessionId}/messages`, {
            text,
          });
        } catch (err) {
          if (!isSessionGone(err)) throw err;
          // 会话已过期（如后端重启）：自动新建会话并重发一次
          const created = await api.post<SessionSnapshot>("/sessions", {});
          dispatch({ type: "SET_SESSION", session: created });
          response = await api.post<SessionMessageResponse>(
            `/sessions/${created.session_id}/messages`,
            { text },
          );
        }
        dispatch({ type: "SET_SESSION", session: response.session });
        if (options.clearInput !== false) setInput("");
      } catch (err) {
        if (isSessionGone(err)) dispatch({ type: "SET_SESSION", session: null });
        setError(describeError(err, "发送失败，请稍后重试"));
      } finally {
        setSending(false);
      }
    },
    [dispatch, sending, session?.session_id],
  );

  const suggestDefaults = useCallback(async () => {
    if (!session?.session_id || busy) return;
    setError(null);
    setDefaultsBusy(true);
    try {
      const updated = await api.post<SessionSnapshot>(
        `/sessions/${session.session_id}/suggest-defaults`,
        {},
      );
      dispatch({ type: "SET_SESSION", session: updated });
      const beforePending = new Set(
        (session.slots || []).filter((slot) => slot.is_pending).map((slot) => slot.field_id),
      );
      const newlyPending = updated.slots.filter(
        (slot) => slot.is_pending && !beforePending.has(slot.field_id),
      );
      toast(
        newlyPending.length > 0
          ? `已采用默认建议补齐 ${newlyPending.length} 项（待确认）：${newlyPending
              .map((slot) => slot.label || slot.field_id)
              .join("、")}，请逐项确认或修改`
          : "当前没有可默认填充的缺失项",
        newlyPending.length > 0 ? "ok" : "default",
      );
    } catch (err) {
      if (isSessionGone(err)) dispatch({ type: "SET_SESSION", session: null });
      setError(describeError(err, "填入默认建议失败，请稍后重试"));
    } finally {
      setDefaultsBusy(false);
    }
  }, [busy, dispatch, session, toast]);

  const resetConversation = useCallback(async () => {
    if (busy) return;
    setError(null);
    setPreviewError(null);
    setResetting(true);
    try {
      if (session?.session_id) {
        let updated: SessionSnapshot;
        try {
          updated = await api.post<SessionSnapshot>(`/sessions/${session.session_id}/reset`, {});
        } catch (err) {
          if (!isSessionGone(err)) throw err;
          updated = await api.post<SessionSnapshot>("/sessions", {});
        }
        dispatch({ type: "SET_SESSION", session: updated });
      }
      dispatch({
        type: "PATCH_STATE",
        patch: {
          generated: false,
          planId: null,
          planName: "",
          profile: null,
          params: null,
          assumptions: [],
          confirmations: [],
          pendingFields: [],
          defaultsConfirmed: false,
          evalResult: null,
          siteRanking: null,
          screenResult: null,
          compareResult: null,
          reportState: null,
        },
      });
      setInput("");
      toast("已清空对话与当前方案状态（点位快照与已保存版本保留）");
    } catch (err) {
      if (isSessionGone(err)) dispatch({ type: "SET_SESSION", session: null });
      setError(describeError(err, "清空对话失败，请稍后重试"));
    } finally {
      setResetting(false);
    }
  }, [busy, dispatch, session, toast]);

  const confirmSlot = useCallback(
    async (slot: SlotView, newValue?: string) => {
      const sessionId = session?.session_id;
      if (!sessionId) throw new Error("尚未创建对话会话，请先发送一条消息。");
      try {
        const updated = await api.post<SessionSnapshot>(
          `/sessions/${sessionId}/slots/${slot.field_id}/confirm`,
          newValue === undefined ? {} : { new_value: newValue },
        );
        dispatch({ type: "SET_SESSION", session: updated });
        setFlashField(slot.field_id);
        toast(
          newValue === undefined
            ? `已确认「${slot.label || slot.field_id}」：${slot.display_value}`
            : `已修改并确认「${slot.label || slot.field_id}」`,
          "ok",
        );
      } catch (err) {
        if (isSessionGone(err)) dispatch({ type: "SET_SESSION", session: null });
        throw err;
      }
    },
    [dispatch, session?.session_id, toast],
  );

  const rejectSlot = useCallback(
    async (slot: SlotView) => {
      const sessionId = session?.session_id;
      if (!sessionId) throw new Error("尚未创建对话会话，请先发送一条消息。");
      try {
        const updated = await api.post<SessionSnapshot>(
          `/sessions/${sessionId}/slots/${slot.field_id}/reject`,
          {},
        );
        dispatch({ type: "SET_SESSION", session: updated });
        toast(`已拒绝「${slot.label || slot.field_id}」：该槽位退回「待补充」，不会进入方案与测算`);
      } catch (err) {
        if (isSessionGone(err)) dispatch({ type: "SET_SESSION", session: null });
        throw err;
      }
    },
    [dispatch, session?.session_id, toast],
  );

  const runPreview = useCallback(
    async (payload: GeneratedPlanPayload) => {
      setPreviewLoading(true);
      setPreviewError(null);
      try {
        const result = await api.post<EvaluateResponse>("/calc/evaluate", {
          profile: payload.profile,
          params: payload.params,
          snapshot: state.snapshot ?? undefined,
          reference_store:
            state.calcOptions.useRef && state.calcOptions.referenceStore
              ? state.calcOptions.referenceStore
              : undefined,
          defaults_confirmed: state.defaultsConfirmed,
          pending_fields: payload.pending_fields,
          include_monte_carlo: false,
          include_cashflow: false,
          include_lifecycle: false,
        });
        dispatch({ type: "SET_EVAL_RESULT", result });
      } catch (err) {
        dispatch({ type: "SET_EVAL_RESULT", result: null });
        setPreviewError(describeError(err, "测算快览生成失败，可直接前往测算页重试"));
      } finally {
        setPreviewLoading(false);
      }
    },
    [
      dispatch,
      state.calcOptions.referenceStore,
      state.calcOptions.useRef,
      state.defaultsConfirmed,
      state.snapshot,
    ],
  );

  const generatePlan = useCallback(async () => {
    if (!session?.session_id || !session.can_generate || busy) return;
    setError(null);
    setGenerating(true);
    try {
      const payload = await api.post<GeneratedPlanPayload>(
        `/sessions/${session.session_id}/generate-plan`,
        {},
      );
      dispatch({ type: "APPLY_GENERATED_PLAN", payload });
      toast(`已生成方案「${payload.plan_name}」：只使用已确认 / 你填写的信息`, "ok");
      await runPreview(payload);
      window.setTimeout(scrollToResult, 60);
    } catch (err) {
      if (isSessionGone(err)) dispatch({ type: "SET_SESSION", session: null });
      setError(describeError(err, "生成方案失败，请稍后重试"));
    } finally {
      setGenerating(false);
    }
  }, [busy, dispatch, runPreview, scrollToResult, session, toast]);

  const quickDefault = useCallback(async () => {
    if (busy) return;
    setError(null);
    setQuickBusy(true);
    try {
      const payload = await api.post<GeneratedPlanPayload>("/sessions/quick-default", {});
      dispatch({ type: "APPLY_GENERATED_PLAN", payload });
      toast("已载入示例方案（含示例默认成本参数，可在测算页继续调整）", "ok");
      await runPreview(payload);
      window.setTimeout(scrollToResult, 60);
    } catch (err) {
      setError(describeError(err, "载入示例方案失败，请稍后重试"));
    } finally {
      setQuickBusy(false);
    }
  }, [busy, dispatch, runPreview, scrollToResult, toast]);

  const handleSubmit = useCallback(() => {
    if (busy) return;
    void sendMessage(input);
  }, [busy, input, sendMessage]);

  const fillInput = useCallback((text: string) => {
    setInput(text);
    inputRef.current?.focus();
  }, []);

  // 快捷键：`/` 聚焦命令 Dock；`Ctrl/⌘ + Enter` 生成方案
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const typing = Boolean(
        target &&
          (target.tagName === "INPUT" ||
            target.tagName === "TEXTAREA" ||
            target.tagName === "SELECT" ||
            target.isContentEditable),
      );
      if (
        event.key === "/" &&
        !typing &&
        !event.metaKey &&
        !event.ctrlKey &&
        !event.altKey
      ) {
        event.preventDefault();
        inputRef.current?.focus();
        return;
      }
      if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
        event.preventDefault();
        if (canGenerate && !busy) void generatePlan();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [busy, canGenerate, generatePlan]);

  return (
    <div className="dialogue-view">
      <HeroIntro
        compact={compactHero}
        demoSentence={demoSentence}
        input={input}
        inputRef={inputRef}
        sending={sending}
        quickBusy={quickBusy}
        onInputChange={setInput}
        onSubmit={handleSubmit}
        onFillExample={fillInput}
        onSkipConversation={() => void quickDefault()}
      />

      {error ? (
        <div className="dialogue-alert">
          <Banner tone="bad" title="操作未完成">
            {error}
          </Banner>
        </div>
      ) : null}

      {workbenchOpen && session ? (
        <section className="work dialogue-work" aria-label="对话工作台">
          <ChatPanel
            messages={messages}
            modeText={modeText}
            llmNote={session.last_turn_note}
            sending={sending}
            nextQuestion={session.next_question}
            canGenerate={canGenerate}
            defaultsBusy={defaultsBusy}
            resetting={resetting}
            busy={busy}
            onUseDefault={() => void sendMessage("默认", { clearInput: false })}
            onConfirmByChat={() => void sendMessage("确认", { clearInput: false })}
            onSuggestDefaults={() => void suggestDefaults()}
            onReset={() => void resetConversation()}
            onFillDemo={() => fillInput(demoSentence)}
          />
          <ProfilePanel
            slots={session.slots}
            keyProgress={session.key_progress}
            canGenerate={canGenerate}
            generating={generating}
            flashFieldId={flashField}
            onConfirm={(slot) => confirmSlot(slot)}
            onEditConfirm={(slot, raw) => confirmSlot(slot, raw)}
            onReject={(slot) => rejectSlot(slot)}
            onGenerate={() => void generatePlan()}
          />
        </section>
      ) : null}

      <PlanPreview
        previewLoading={previewLoading}
        previewError={previewError}
        resultRef={resultRef}
      />
    </div>
  );
}

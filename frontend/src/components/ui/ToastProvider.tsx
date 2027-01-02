import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type JSX,
  type ReactNode,
} from "react";
import "./ui.css";

export type ToastTone = "default" | "ok" | "warn" | "bad";

export interface ToastOptions {
  /** 展示时长（毫秒），默认 2400 */
  duration?: number;
}

export interface ToastContextValue {
  /** 底部黑药丸提示：`toast("已复制测算摘要", "ok")` */
  toast: (message: string, tone?: ToastTone, options?: ToastOptions) => void;
}

const ToastContext = createContext<ToastContextValue | null>(null);

const DEFAULT_DURATION = 2400;

/** 读取全局 Toast 能力；未包裹 `ToastProvider` 时安全空转（不抛错）。 */
export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    return { toast: () => undefined };
  }
  return ctx;
}

interface ToastState {
  message: string;
  tone: ToastTone;
  visible: boolean;
  /** 每次触发自增，保证同文案连续触发也会重置过渡 */
  seq: number;
}

export interface ToastProviderProps {
  children: ReactNode;
}

/**
 * 全局 Toast：底部黑药丸（`role="status"` + `aria-live="polite"`），
 * 语义色以药丸内的圆点表达，主体始终为黑药丸（全页唯一重物）。
 */
export function ToastProvider({ children }: ToastProviderProps): JSX.Element {
  const [state, setState] = useState<ToastState>({
    message: "",
    tone: "default",
    visible: false,
    seq: 0,
  });
  const timerRef = useRef<number | null>(null);

  const clearTimer = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const toast = useCallback<ToastContextValue["toast"]>(
    (message, tone = "default", options = {}) => {
      const duration = options.duration ?? DEFAULT_DURATION;
      clearTimer();
      setState((prev) => ({
        message,
        tone,
        visible: Boolean(message),
        seq: prev.seq + 1,
      }));
      timerRef.current = window.setTimeout(() => {
        setState((prev) => ({ ...prev, visible: false }));
        timerRef.current = null;
      }, Math.max(0, duration));
    },
    [clearTimer],
  );

  useEffect(() => clearTimer, [clearTimer]);

  const value = useMemo<ToastContextValue>(() => ({ toast }), [toast]);

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div
        className={`toast${state.visible ? " show" : ""}`}
        role="status"
        aria-live="polite"
        aria-atomic="true"
        data-tone={state.tone}
        data-seq={state.seq}
      >
        {state.tone !== "default" ? <span className="toast-dot" aria-hidden="true" /> : null}
        {state.message}
      </div>
    </ToastContext.Provider>
  );
}

export default ToastProvider;

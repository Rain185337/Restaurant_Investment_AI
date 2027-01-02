import { useEffect, useRef, type JSX } from "react";
import Card from "@/components/ui/Card";
import Chip from "@/components/ui/Chip";
import Tag from "@/components/ui/Tag";
import type { ChatMessage, NextQuestion } from "@/types/api";
import { formatSuggestionValue, modeNoteText } from "./helpers";

export interface ChatPanelProps {
  messages: ChatMessage[];
  /** 当前抽取模式中文文案（规则抽取模式 / LLM 增强模式） */
  modeText: string;
  /** 本轮 LLM 说明（`session.last_turn_note`），无则空 */
  llmNote?: string;
  sending: boolean;
  nextQuestion: NextQuestion | null;
  canGenerate: boolean;
  defaultsBusy: boolean;
  resetting: boolean;
  busy: boolean;
  onUseDefault: () => void;
  onConfirmByChat: () => void;
  onSuggestDefaults: () => void;
  onReset: () => void;
  onFillDemo: () => void;
}

/**
 * 左侧对话区：抽取模式标识 + 消息气泡 + AI 思考三点动效 + 下一问提示与快捷回复芯片
 * （含「采用默认建议」与「清空对话」）。
 */
export default function ChatPanel({
  messages,
  modeText,
  llmNote,
  sending,
  nextQuestion,
  canGenerate,
  defaultsBusy,
  resetting,
  busy,
  onUseDefault,
  onConfirmByChat,
  onSuggestDefaults,
  onReset,
  onFillDemo,
}: ChatPanelProps): JSX.Element {
  const msgsRef = useRef<HTMLDivElement | null>(null);
  const isLlm = modeText.includes("LLM");

  useEffect(() => {
    const node = msgsRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [messages.length, sending]);

  const defaultText =
    nextQuestion && nextQuestion.default !== undefined && nextQuestion.default !== null
      ? formatSuggestionValue(nextQuestion.field_id, nextQuestion.default)
      : null;

  return (
    <Card
      className="chat chat-panel"
      heading="对话"
      hint={`抽取模式：${modeText}`}
      headingLevel="h2"
      bodyPadding={false}
      actions={
        <Tag tone={isLlm ? "info" : "user"} dot>
          {modeText}
        </Tag>
      }
    >
      <p className="mode-note">{modeNoteText(modeText)}</p>
      {llmNote ? <p className="mode-llm-note">LLM 说明：{llmNote}</p> : null}

      <div className="msgs" ref={msgsRef} aria-live="polite" aria-label="对话记录">
        {messages.map((message, index) => {
          const isUser = message.role === "user";
          return (
            <div
              key={`${message.role}-${index}-${message.at || ""}`}
              className={`msg ${isUser ? "user" : "bot"}`}
            >
              <span className="sr-only">{isUser ? "你说：" : "助手："}</span>
              {message.text}
            </div>
          );
        })}
        {sending ? (
          <div className="typing" role="status" aria-label="AI 正在思考">
            <i aria-hidden="true" />
            <i aria-hidden="true" />
            <i aria-hidden="true" />
          </div>
        ) : null}
      </div>

      <div className="chat-foot">
        {nextQuestion ? (
          <div className="next-q" aria-label="下一个问题">
            <div className="next-q-head">
              <Tag tone="warn">下一问</Tag>
              <b>{nextQuestion.label || nextQuestion.field_id}</b>
            </div>
            <p>{nextQuestion.question}</p>
            {defaultText ? (
              <p className="muted next-q-default">
                默认建议：{defaultText}（仅作建议，不会自动采用；点下方快捷芯片或直接回复）
              </p>
            ) : null}
          </div>
        ) : canGenerate ? (
          <div className="next-q done" role="status">
            关键信息已齐全并确认 ✓ 可点击右侧「生成方案」进入测算。
          </div>
        ) : null}

        <div className="quick" aria-label="快捷回复">
          {nextQuestion?.confirm && defaultText ? (
            <Chip onClick={onConfirmByChat} disabled={busy}>
              确认「{defaultText}」
            </Chip>
          ) : nextQuestion?.default !== undefined && nextQuestion?.default !== null && defaultText ? (
            <Chip onClick={onUseDefault} disabled={busy}>
              采用默认「{defaultText}」
            </Chip>
          ) : null}
          <Chip onClick={onSuggestDefaults} disabled={busy || defaultsBusy}>
            {defaultsBusy ? "填入中…" : "采用默认建议"}
          </Chip>
          <Chip onClick={onFillDemo} disabled={busy}>
            填入示例原句
          </Chip>
          <Chip onClick={onReset} disabled={busy || resetting}>
            {resetting ? "清空中…" : "清空对话"}
          </Chip>
        </div>
      </div>
    </Card>
  );
}

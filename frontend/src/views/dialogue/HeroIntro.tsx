import type { JSX, RefObject } from "react";
import Chip from "@/components/ui/Chip";
import GlowBackdrop from "@/components/ui/GlowBackdrop";
import PillButton from "@/components/ui/PillButton";
import RotatorPill from "@/components/ui/RotatorPill";
import { examplePrompts, FLOW_STEPS, ROTATOR_WORDS } from "./helpers";

export interface HeroIntroProps {
  /** 已进入工作台（或已载入示例方案）时收拢 Hero：只保留标题与命令 Dock */
  compact: boolean;
  demoSentence: string;
  input: string;
  inputRef: RefObject<HTMLInputElement | null>;
  sending: boolean;
  quickBusy: boolean;
  onInputChange: (value: string) => void;
  onSubmit: () => void;
  onFillExample: (sentence: string) => void;
  onSkipConversation: () => void;
}

/**
 * 首屏：GlowBackdrop 呼吸光场 + RotatorPill 换词药丸 + 命令 Dock（`/` 聚焦、`Enter` 发送）
 * + 3 个示例原句芯片 + 5 步流程预览 + 「跳过对话，直接体验示例方案」次级文字链。
 */
export default function HeroIntro({
  compact,
  demoSentence,
  input,
  inputRef,
  sending,
  quickBusy,
  onInputChange,
  onSubmit,
  onFillExample,
  onSkipConversation,
}: HeroIntroProps): JSX.Element {
  const examples = examplePrompts(demoSentence);
  const canSubmit = input.trim().length > 0 && !sending && !quickBusy;

  return (
    <section
      className={`hero dialogue-hero${compact ? " compact" : ""}`}
      aria-labelledby="dialogueHeroTitle"
    >
      <GlowBackdrop />
      <span className="eyebrow">餐饮开店 · 选址与投资测算 Agent</span>
      <h1 id="dialogueHeroTitle">
        一句话，算清这家店{" "}
        <RotatorPill words={ROTATOR_WORDS} />
      </h1>
      <p className="sub">
        描述你的开店想法，我会抽取关键信息、请你逐项确认，再用位置数据与成本模型给出回本周期、保本客流与风险清单。
      </p>

      <form
        className="dock"
        autoComplete="off"
        onSubmit={(event) => {
          event.preventDefault();
          onSubmit();
        }}
      >
        <label htmlFor="dialogue-ask" className="sr-only">
          输入你的开店需求或回答
        </label>
        <input
          id="dialogue-ask"
          ref={inputRef}
          value={input}
          onChange={(event) => onInputChange(event.target.value)}
          placeholder={
            compact
              ? "回答问题，或补充 / 修改任何信息…"
              : "例如：我想在成都春熙路开一家 40㎡ 的奶茶加盟店，预算 30 万"
          }
        />
        <span className="kbd" aria-hidden="true">
          /
        </span>
        <PillButton type="submit" loading={sending} disabled={!canSubmit}>
          发送 <span aria-hidden="true">↵</span>
        </PillButton>
      </form>

      <div className="examples" aria-label="示例原句" inert={compact || undefined}>
        {examples.map((example) => (
          <Chip
            key={example.label}
            title={example.sentence}
            onClick={() => onFillExample(example.sentence)}
          >
            {example.label}
          </Chip>
        ))}
      </div>

      <div className="hero-extras" inert={compact || undefined}>
        <div className="flow" aria-label="工作流程">
          {FLOW_STEPS.map((step) => (
            <span key={step}>{step}</span>
          ))}
        </div>
        <div className="hero-skip">
          <button
            type="button"
            className="text-link"
            onClick={onSkipConversation}
            disabled={quickBusy}
          >
            {quickBusy ? "正在载入示例方案…" : "跳过对话，直接体验示例方案"}
          </button>
        </div>
      </div>
    </section>
  );
}

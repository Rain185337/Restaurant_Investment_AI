import { createContext, useContext } from "react";
import type { Dispatch } from "react";
import type { MetaResponse, TemplateMeta, ViewKey } from "@/types/api";
import type { WorkspaceAction, WorkspaceState } from "@/store/workspace";
import type { CalcForms } from "./model";

export interface CalcEvalError {
  message: string;
  hint?: string;
  status?: number;
  field?: string;
}

export interface CalcContextValue {
  state: WorkspaceState;
  dispatch: Dispatch<WorkspaceAction>;
  navigate: (view: ViewKey) => void;
  forms: CalcForms;
  patchForms: (patch: Partial<CalcForms>) => void;
  templates: TemplateMeta[];
  templateApplying: boolean;
  templateError: string | null;
  applyTemplate: (key: string) => Promise<void>;
  evalError: CalcEvalError | null;
  evaluating: boolean;
  pending: boolean;
  meta: MetaResponse | null;
}

export const CalcContext = createContext<CalcContextValue | null>(null);

export function useCalcContext(): CalcContextValue {
  const ctx = useContext(CalcContext);
  if (!ctx) throw new Error("useCalcContext 必须在 CalcView 内使用");
  return ctx;
}

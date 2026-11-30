import {
  typeLabels,
  stageLabels,
  difficultyLabels,
  personaLabels,
} from "../types";
export const typeLabel = (value: string) => typeLabels[value] || value;
export const stageLabel = (value: string) => stageLabels[value] || value;
export const difficultyLabel = (value: string) =>
  difficultyLabels[value] || value;
export const personaLabel = (value: string) => personaLabels[value] || value;

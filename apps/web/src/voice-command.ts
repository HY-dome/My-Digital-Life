export type LifeCommand = "IDLE" | "WALK" | "TURN" | "SIT" | "STAND" | "WAVE" | "LOOK" | "PAUSE" | "STOP";

const aliases: Record<string, LifeCommand> = {
  "待机": "IDLE", "原地待命": "IDLE", "停止待机": "IDLE", "idle": "IDLE",
  "走路": "WALK", "走起来": "WALK", "向前走": "WALK", "行走": "WALK", "walk": "WALK",
  "转身": "TURN", "转过身": "TURN", "转一圈": "TURN", "turn": "TURN",
  "坐下": "SIT", "坐下来": "SIT", "sit": "SIT",
  "站起来": "STAND", "起立": "STAND", "站立": "STAND", "stand": "STAND",
  "挥手": "WAVE", "挥挥手": "WAVE", "打招呼": "WAVE", "wave": "WAVE",
  "看这里": "LOOK", "看着我": "LOOK", "观察": "LOOK", "看向前方": "LOOK", "look": "LOOK",
  "暂停": "PAUSE", "暂停动作": "PAUSE", "pause": "PAUSE",
  "停止": "STOP", "停止动作": "STOP", "紧急停止": "STOP", "stop": "STOP"
};

export function parseLifeCommand(input: string): LifeCommand | null {
  if (typeof input !== "string") return null;
  let phrase = input.trim().toLocaleLowerCase().replace(/[，。！？、,.!?;；：:\s]/g, "");
  phrase = phrase.replace(/^(麻烦你|请你|麻烦|帮我|请)/, "").replace(/(一下|吧|好吗|可以吗)$/, "");
  return aliases[phrase] ?? null;
}

export const LIFE_COMMANDS: readonly LifeCommand[] = [
  "IDLE", "WALK", "TURN", "SIT", "STAND", "WAVE", "LOOK", "PAUSE", "STOP"
];

import { describe, expect, it } from "vitest";
import { parseLifeCommand } from "./voice-command";

describe("parseLifeCommand", () => {
  it.each([
    ["请站起来", "STAND"],
    ["请你站起来", "STAND"],
    ["麻烦你坐下吧", "SIT"],
    ["帮我挥挥手", "WAVE"],
    ["向前走。", "WALK"],
    ["暂停动作", "PAUSE"],
    ["紧急停止！", "STOP"],
    ["Turn", "TURN"],
    ["look", "LOOK"],
    ["待机", "IDLE"]
  ])("maps the explicit phrase %s to %s", (phrase, action) => {
    expect(parseLifeCommand(phrase)).toBe(action);
  });

  it.each(["你好", "讲个故事", "不要停止", "走到门口", "打开门", ""])(
    "does not execute an unsupported or ambiguous request: %s",
    (phrase) => expect(parseLifeCommand(phrase)).toBeNull()
  );
});

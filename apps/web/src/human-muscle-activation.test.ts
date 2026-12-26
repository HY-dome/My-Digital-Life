import { describe, expect, it } from "vitest";
import { stepMuscleActivation, type MuscleActivationParameters } from "./human-muscle-activation";

const parameters: MuscleActivationParameters = { activation_time_constant_seconds: 0.04, deactivation_time_constant_seconds: 0.06 };

describe("sandbox muscle activation dynamics", () => {
  it("moves activation toward neural excitation with an exact exponential step", () => {
    const result = stepMuscleActivation(parameters, { activation: 0 }, 1, 0.04);
    expect(result.next_activation).toBeCloseTo(1 - Math.exp(-1), 12);
    expect(result.time_constant_seconds).toBe(0.04);
    expect(result.model_status).toBe("sandbox_estimate");
  });

  it("uses a separate deactivation time constant when excitation falls", () => {
    const result = stepMuscleActivation(parameters, { activation: 1 }, 0, 0.06);
    expect(result.next_activation).toBeCloseTo(Math.exp(-1), 12);
    expect(result.time_constant_seconds).toBe(0.06);
  });

  it("keeps activation bounded and converges monotonically toward the input", () => {
    const first = stepMuscleActivation(parameters, { activation: 0.2 }, 0.8, 0.01);
    const second = stepMuscleActivation(parameters, { activation: first.next_activation }, 0.8, 0.01);
    expect(first.next_activation).toBeGreaterThan(0.2);
    expect(second.next_activation).toBeGreaterThan(first.next_activation);
    expect(second.next_activation).toBeLessThan(0.8);
    const falling = stepMuscleActivation(parameters, { activation: 0.8 }, 0.2, 0.01);
    expect(falling.next_activation).toBeLessThan(0.8);
    expect(falling.next_activation).toBeGreaterThan(0.2);
  });

  it("rejects non-finite and out-of-range inputs", () => {
    expect(() => stepMuscleActivation(parameters, { activation: 0 }, 1.1, 0.01)).toThrow(/神经兴奋输入/);
    expect(() => stepMuscleActivation(parameters, { activation: Number.NaN }, 0.5, 0.01)).toThrow(/当前肌肉激活状态/);
    expect(() => stepMuscleActivation(parameters, { activation: 0 }, 0.5, 1)).toThrow(/模拟时间步长/);
    expect(() => stepMuscleActivation({ ...parameters, activation_time_constant_seconds: 0 },
      { activation: 0 }, 0.5, 0.01)).toThrow(/肌肉激活时间常数/);
  });
});
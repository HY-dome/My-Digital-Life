# Safety boundaries

1. The initial system is a virtual simulation, not a medical device or real-world robotics controller.
2. Autonomy is disabled by default and cannot be enabled in the current prototype.
3. Every future autonomous action must pass a deterministic validator before execution.
4. PAUSE and STOP must be handled outside model inference and must preempt queued actions.
5. STOP must cancel pending autonomous work, disable autonomy, and leave an auditable event.
6. External device, account, payment, vehicle, or physical-world control is out of scope unless separately designed with explicit permissions and safeguards.
7. Simulated heart rate, fatigue, hydration, and other physiology values are fictional state variables, not measurements.
8. Never commit credentials. Use environment variables and secret managers.

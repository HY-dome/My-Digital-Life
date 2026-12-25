# Voice and text command control

The browser control console supports a deliberately narrow command vocabulary for the current life-instance command API.

## Supported actions

| Action | Chinese examples | Effect |
|---|---|---|
| IDLE | 待机、原地待命 | Requests the idle action |
| WALK | 走路、走起来、向前走 | Requests the walk action |
| TURN | 转身、转过身、转一圈 | Requests the turn action |
| SIT | 坐下、坐下来 | Requests the sit action |
| STAND | 站起来、起立、站立 | Requests the stand action |
| WAVE | 挥手、挥挥手、打招呼 | Requests the wave action |
| LOOK | 看这里、看着我、观察 | Requests the look action |
| PAUSE | 暂停、暂停动作 | Requests pause |
| STOP | 停止、停止动作、紧急停止 | Requests stop |

The parser accepts exact allowlisted phrases after removing a small set of polite prefixes, punctuation and trailing polite particles. It does not infer arbitrary goals, locations, object interactions or conversational intent. Unknown phrases are displayed and never sent to the life API.

## Browser speech behavior

- Speech recognition is started only after the user presses the microphone control; there is no background microphone capture.
- Recognition uses the browser's Web Speech implementation when available. Browser support, microphone permissions, secure-context requirements and language quality vary.
- Some browser implementations may transmit audio to a vendor speech service. This feature does not guarantee offline or on-device recognition.
- Typed commands remain available when speech recognition is unsupported or permission is denied.
- Optional spoken feedback uses the browser's speech synthesis API.
- Recognition is one-shot rather than continuous listening. The user must explicitly start it again for another spoken command.

## Current limitations

This is a deterministic command adapter, not the AI cognitive core. It does not provide open-ended conversation, speech understanding, dialogue memory, emotion recognition, speaker identification, or autonomous planning. It forwards only the allowlisted action to the existing life-instance API.

The existing action endpoint currently records/handles life commands; it does not yet prove that a semantic action has been translated into validated MHR animation data. The 3D viewport still needs an explicit, tested bridge from action events to MHR motion clips before WALK/SIT/STAND/WAVE can be represented as verified body movement.

Autonomy remains disabled by default. Voice input cannot enable autonomous behavior or authorize any external action.

# 第三方版权与许可证通知

本文件记录本仓库实际采用的第三方代码/算法来源。项目根目录的 `LICENSE` 仍保持项目自身许可状态原文；本文件及随附第三方许可证副本不代表项目整体已获得开源许可。

## OpenSim SimmSpline

**上游项目：** OpenSim / opensim-core  
**上游固定提交：** `7e60ab548bd77562a78d1fdac1447a7bec64c17f`  
**参考源文件：** https://github.com/opensim-org/opensim-core/blob/7e60ab548bd77562a78d1fdac1447a7bec64c17f/OpenSim/Common/SimmSpline.cpp  
**原作者：** Peter Loan  
**原版权声明：** Copyright (c) 2005-2017 Stanford University and the Authors  
**许可证：** Apache License, Version 2.0  
**许可证原文副本：** [third_party_licenses/OpenSim-Apache-2.0.txt](third_party_licenses/OpenSim-Apache-2.0.txt)

### 修改说明

本项目在 `tools/import_opensim_body_parameters.py` 中以 Python 重新实现 OpenSim SimmSpline 的三次样条系数求解与求值流程，包含一阶、二阶导数及端点斜率线性外推；另外增加有限数值、节点数量、X 严格递增校验，并支持嵌套 MultiplierFunction。该实现不是 OpenSim 源码的逐字复制，也不是完整 OpenSim 运行时，不能据此宣称完成官方运行时数值一致性验证。

### 上游原始版权与许可证声明

以下为上游 `SimmSpline.cpp` 文件头中的版权/许可声明原文：

```text
Copyright (c) 2005-2017 Stanford University and the Authors
Author(s): Peter Loan

Licensed under the Apache License, Version 2.0 (the "License"); you may
not use this file except in compliance with the License. You may obtain a
copy of the License at http://www.apache.org/licenses/LICENSE-2.0.

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
```

### OpenSim 上游 NOTICE 原文

以下保留上游 NOTICE 中的项目身份、资金支持和建议引用信息；其内容不表示 OpenSim 对本项目的认可。

```text
OpenSim: NOTICE
---------------
The OpenSim API uses the open source Apache 2.0 license (below), making it
suitable for any use commercial, government, academic, or personal. Please see
the notes below the license for more information about how to acknowledge us.

/* -------------------------------------------------------------------------- *
 *                               OpenSim License                              *
 * -------------------------------------------------------------------------- *
 * The OpenSim API is a toolkit for musculoskeletal modeling and simulation.  *
 * See http://opensim.stanford.edu and the NOTICE file for more information.  *
 * OpenSim is developed at Stanford University and supported by the US        *
 * National Institutes of Health (U54 GM072970, P2C HD065690, U54 EB020405)   *
 * and by DARPA through the Warrior Web program.                              *
 *                                                                            *
 * Copyright (c) 2005-2017 Stanford University and the Authors                *
 *                                                                            *
 * Licensed under the Apache License, Version 2.0 (the "License"); you may    *
 * not use this file except in compliance with the License. You may obtain a  *
 * copy of the License at http://www.apache.org/licenses/LICENSE-2.0.         *
 *                                                                            *
 * Unless required by applicable law or agreed to in writing, software        *
 * distributed under the License is distributed on an "AS IS" BASIS,          *
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.   *
 * See the License for the specific language governing permissions and        *
 * limitations under the License.                                             *
 * -------------------------------------------------------------------------- */

How to Acknowledge Us
---------------------
Acknowledging the OpenSim project helps us and helps you. It allows us to track
our impact, which is essential for securing funding to improve the software and
provide support to our users (you). We would be extremely grateful if you
acknowledge us by citing the following papers.

Delp SL, Anderson FC, Arnold AS, Loan P, Habib A, John CT, Guendelman E, Thelen
DG. OpenSim: Open-source Software to Create and Analyze Dynamic Simulations of
Movement. IEEE Transactions on Biomedical Engineering. (2007)

Seth A, Sherman M, Reinbolt JA,  Delp SL. OpenSim: a musculoskeletal modeling
and simulation framework for in silico investigations and exchange.
Procedia IUTAM. (2011)

Please note that OpenSim employs its own exact method of computing moment-arms 
and does not numerically compute the partial derivative of muscle length w.r.t.
joint angle. Please use the following when for a reference to how OpenSim computes 
moment-arms.

Sherman MA, Seth A, Delp SL. What is a Moment Arm? Calculating Muscle Effectiveness
in Biomechanical Models Using Generalized Coordinates. ASME. International Design
Engineering Technical Conferences and Computers and Information in Engineering
Conference, Volume 7B: 9th International Conference on Multibody Systems, Nonlinear
Dynamics, and Control. (2013)

We would also be grateful if you mention that OpenSim is funded by NIH Roadmap
grant U54 GM072970, the NIH research infrastructure grant P2C HD065690, the NIH
BD2K Initiative grant U54 EB020405 and the DARPA Warrior Web Program. We greatly 
appreciate this support, and the NIH and DARPA appreciate knowing that their funds 
are having an impact, particularly on medical research and human health.

If you use plugins, models, or other components contributed by your fellow
researchers, you must acknowledge their work as described in the license that
accompanies each of these files.
```

### 中文说明

OpenSim 是由 Stanford University 开发的肌肉骨骼建模与模拟工具包。SimmSpline 的上游作者为 Peter Loan。项目参考并重新实现其样条算法时，保留上游版权、Apache-2.0 许可及 NOTICE 致谢信息。Apache-2.0 许可证全文副本随本仓库保存于上述路径；具体权利和义务以许可证原文为准。


## OpenSim PiecewiseLinearFunction

**上游项目：** OpenSim / opensim-core  
**参考文件：** https://github.com/opensim-org/opensim-core/blob/main/OpenSim/Common/PiecewiseLinearFunction.cpp  
**上游文件 Blob SHA：** `46166f4ce55fd0a5d91cd26bb7d8481c2593f623`  
**原作者：** Peter Loan  
**原版权声明：** Copyright (c) 2005-2017 Stanford University and the Authors  
**许可证：** Apache License, Version 2.0（全文副本见 `third_party_licenses/OpenSim-Apache-2.0.txt`）。

本项目以 Python 重新实现 OpenSim PiecewiseLinearFunction 的斜率系数、分段求值、一阶导数、零二阶导数和端点斜率外推；对重复 X 节点采用上游 `TINY_NUMBER = 0.0000001` 的最小区间长度策略，并加强有限数值与节点顺序校验。此实现不包含完整 OpenSim 运行时。上游原始版权及许可证声明见本文件前述 OpenSim NOTICE/许可证说明。


## OpenSim PiecewiseConstantFunction

**上游项目：** OpenSim / opensim-core  
**参考文件：** https://github.com/opensim-org/opensim-core/blob/main/OpenSim/Common/PiecewiseConstantFunction.cpp  
**上游文件 Blob SHA：** `89609f9e0e997e78e715f1f41ea6c9d53ad37b67`  
**原作者：** Peter Loan  
**原版权声明：** Copyright (c) 2005-2017 Stanford University and the Authors  
**许可证：** Apache License, Version 2.0（全文副本见 `third_party_licenses/OpenSim-Apache-2.0.txt`）。

本项目以 Python 重新实现阶梯函数值、端点值钳制以及零阶/一阶/二阶导数行为，并增加输入校验。该实现不是完整 OpenSim 运行时。上游原始版权和许可证声明见本文件前述 OpenSim NOTICE/许可证说明。


## OpenSim StepFunction 与 Simbody Function::Step

**OpenSim 源文件：** https://github.com/opensim-org/opensim-core/blob/main/OpenSim/Common/StepFunction.cpp（Blob SHA `9dd85bf1fe31e14a4d5a0a323b87c57511dcb606`）  
**OpenSim 作者/版权：** Ajay Seth；Copyright (c) 2005-2017 Stanford University and the Authors。  
**Simbody 源文件：** [Function.h](https://github.com/simbody/simbody/blob/master/SimTKcommon/include/SimTKcommon/internal/Function.h)（Blob SHA `3929d95a4ea2b1b826dbccaf7250a624d0c3eaec`）和 [Scalar.h](https://github.com/simbody/simbody/blob/master/SimTKcommon/Scalar/include/SimTKcommon/Scalar.h)（Blob SHA `812e2b392dd0798565a70cfa4e47b4fbd477d8eb`）。  
**Simbody 作者/版权：** Peter Eastman；贡献者 Michael Sherman；Portions copyright (c) 2008-15 Stanford University and the Authors；Scalar.h Portions copyright (c) 2005-12 Stanford University and the Authors。  
**许可证：** Apache License, Version 2.0；Simbody 许可证全文副本见 `third_party_licenses/Simbody-Apache-2.0.txt`；OpenSim 许可证副本见 `third_party_licenses/OpenSim-Apache-2.0.txt`。

OpenSim 的 StepFunction 将计算委托给 SimTK `Function::Step`。本项目以 Python 重新实现五次平滑阶跃、上升/下降过渡、一、二阶导数和端点常值行为，并对参数进行额外校验。该实现不是完整 OpenSim/Simbody 运行时，也不构成上游背书。


### OpenSim CustomJoint / SpatialTransform 与 Simbody FunctionBased 速度雅可比

- OpenSim：[CustomJoint.cpp](https://github.com/opensim-org/opensim-core/blob/main/OpenSim/Simulation/SimbodyEngine/CustomJoint.cpp)（上游文件 Blob SHA `423c028f216bcad3395e7905686b92e3a24e8f81`），作者 Frank C. Anderson、Peter Loan、Ajay Seth；版权 Copyright (c) 2005-2025 Stanford University and the Authors；Apache-2.0。
- OpenSim：[SpatialTransform.cpp](https://github.com/opensim-org/opensim-core/blob/main/OpenSim/Simulation/SimbodyEngine/SpatialTransform.cpp)（Blob SHA `df461fd221cbd1356f8b44156d914c0da61f5e87`），作者 Ajay Seth；Apache-2.0。
- Simbody：[MobilizedBody_FunctionBased.h](https://github.com/simbody/simbody/blob/master/Simbody/include/simbody/internal/MobilizedBody_FunctionBased.h)（Blob SHA `92e1977e9ad47d829af30104b92c538b7e3fe2c8`），作者 Peter Eastman，贡献者 Ajay Seth；Portions copyright (c) 2007-13 Stanford University and the Authors；Apache-2.0。
- 本项目修改：根据上游六轴空间变换及 FunctionBased 的 `qdot == u` 定义，以解析方式计算单坐标 TransformAxis 函数的 6×N 父 Frame 空间速度雅可比；旋转轴按前序旋转变换到父 Frame，平移轴按固定父 Frame 轴求导，并将结果接入 CustomJoint FK 输出。
- 范围限制：每个 TransformAxis 当前最多引用一个 Coordinate；雅可比时间导数、加速度偏置项、多坐标函数和反向关节仍未实现。不是 Simbody 官方二进制运行时差分，也不代表上游背书。
- 许可证原文副本：`third_party_licenses/OpenSim-Apache-2.0.txt`、`third_party_licenses/Simbody-Apache-2.0.txt`。


### OpenSim MultivariatePolynomialFunction

- 上游头文件：[OpenSim/Common/MultivariatePolynomialFunction.h](https://github.com/opensim-org/opensim-core/blob/main/OpenSim/Common/MultivariatePolynomialFunction.h)，Blob SHA `6d080125a8b3ca9e28f65c39f6adfe093f973617`。
- 上游实现：[OpenSim/Common/MultivariatePolynomialFunction.cpp](https://github.com/opensim-org/opensim-core/blob/main/OpenSim/Common/MultivariatePolynomialFunction.cpp)，Blob SHA `a2aab08acd3da7826e08d05e04ed82b659fde4b2`。
- 原作者：Antoine Falisse；版权 Copyright (c) 2017-19 Stanford University and the Authors；Apache License 2.0。
- 本项目修改：按上游维度、阶数、组合系数数量及“从最后一个独立变量开始递增幂次”的系数顺序，以 Python 重新实现多元多项式值、梯度和数学 Hessian；支持多坐标 TransformAxis 及 MultiplierFunction 嵌套。
- 上游 MultivariatePolynomialFunction 明确实现一阶导数；本项目额外计算 Hessian 属于本地数学扩展，不宣称与 OpenSim 官方二阶导数 API 一致。该实现仍不是完整 OpenSim 运行时或官方二进制差分。
- 许可证原文副本：`third_party_licenses/OpenSim-Apache-2.0.txt`。


## MuJoCo Python 绑定（固定版本工具依赖）

**上游项目：** Google DeepMind MuJoCo  
**发行版本：** `mujoco==3.16.0`  
**官方发行页：** https://pypi.org/project/mujoco/3.16.0/  
**上游仓库：** https://github.com/google-deepmind/mujoco  
**版权声明：** Copyright 2022 DeepMind Technologies Limited  
**许可证：** Apache License, Version 2.0  
**许可证原文副本：** [third_party_licenses/MuJoCo-Apache-2.0.txt](third_party_licenses/MuJoCo-Apache-2.0.txt)

本项目通过官方 Python 绑定调用 MuJoCo 编译 MJCF、初始化前向动力学并执行指定数量的数值步进；没有复制 MuJoCo 源代码或二进制文件。依赖版本固定在 `tools/mujoco-runtime-requirements.txt`，并纳入 Python 依赖安全审计。MuJoCo 仅作为独立工具/验证环境，不加入主 API 运行依赖。


## HTTPX2 2.18.2（仅开发测试依赖）

**上游项目：** Pydantic / HTTPX2  
**上游仓库：** https://github.com/pydantic/httpx2  
**发行版本：** `httpx2==2.18.2`  
**原作者：** Tom Christie；**维护者：** Pydantic Services Inc.  
**原版权声明：** Copyright © 2026 to present Pydantic Services Inc. and individual contributors. Copyright © 2019 Encode OSS Ltd.  
**许可证：** BSD 3-Clause  
**许可证原文副本：** `third_party_licenses/HTTPX2-BSD-3-Clause.txt`

该包仅加入 API 开发/测试依赖，用于 Starlette TestClient 的测试传输后端；它不加入 API 生产运行时锁文件。HTTPX2 是 HTTPX 项目后续维护路径，项目保留其独立版权与 BSD-3-Clause 条款。

## HTTPcore2 2.18.2（HTTPX2 的传递依赖）

**上游项目：** Pydantic / HTTPX2 仓库中的 HTTPcore2 子项目  
**上游源码：** https://github.com/pydantic/httpx2/tree/main/src/httpcore2  
**发行版本：** `httpcore2==2.18.2`  
**原版权声明：** Copyright © 2026 to present Pydantic Services Inc. and individual contributors. Copyright © 2020 Encode OSS Ltd.  
**许可证：** BSD 3-Clause  
**许可证原文副本：** `third_party_licenses/HTTPcore2-BSD-3-Clause.txt`

该包是 HTTPX2 的底层 HTTP 传输实现，仅作为开发测试依赖的传递依赖；本项目不直接调用其 API。

## Truststore 0.10.5（HTTPX2 / HTTPcore2 的传递依赖）

**上游项目：** Seth Michael Larson / Truststore  
**上游仓库：** https://github.com/sethmlarson/truststore  
**发行版本：** `truststore==0.10.5`  
**原作者/版权：** Seth Michael Larson；Copyright (c) 2022 Seth Michael Larson.  
**许可证：** MIT  
**许可证原文副本：** `third_party_licenses/Truststore-MIT.txt`

该包为 HTTPX2 / HTTPcore2 使用的系统证书存储适配库，仅作为开发测试依赖的传递依赖；本项目不在应用代码中直接调用它。


## MediaPipe Tasks Vision Web SDK 与 BlazePose GHUM 3D 姿态模型

**上游 SDK：** Google AI Edge / MediaPipe Tasks Vision  
**运行版本：** 1.5.0（通过固定版本的 jsDelivr ESM 地址加载；可用环境变量改为自托管地址）  
**上游仓库：** https://github.com/google-ai-edge/mediapipe  
**上游文档：** https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker  
**许可证：** Apache License, Version 2.0  
**许可证原文副本：** third_party_licenses/MediaPipe-Apache-2.0.txt

**姿态模型：** BlazePose GHUM 3D / Pose Landmarker Lite  
**模型资源：** https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task  
**模型卡：** https://storage.googleapis.com/mediapipe-assets/Model%20Card%20BlazePose%20GHUM%203D.pdf  
**模型作者：** Valentin Bazarevsky、Ivan Grishchenko、Eduard Gabriel Bazavan（Google）  
**模型许可证：** Apache License, Version 2.0

### 使用范围与限制

本项目的 LivePoseCapturePanel 使用该模型在浏览器端进行单人 33 点姿态检测，读取二维图像坐标与可见度；当前不会把模型输出的单目 worldLandmarks 当作真实米制坐标，也不会直接写入数字人世界状态。模型卡明确列出单目深度不适用于要求度量级准确性的场景；本项目后续仍以多相机标定与三角测量作为三维坐标估计基础。

本面板不把摄像头视频帧上传到本项目 API；SDK、WASM 和模型文件会从配置的资源地址加载。部署者应根据所采用 SDK 版本的隐私说明检查运行时网络请求，并可通过以下 Vite 环境变量改为自托管资源：
- VITE_MEDIAPIPE_MODULE_URL
- VITE_MEDIAPIPE_WASM_BASE
- VITE_MEDIAPIPE_POSE_MODEL_URL

该组件只有用户主动点击后才请求摄像头权限；停止或卸载组件时会停止媒体轨道并释放推理实例。


### 隐私说明补充

MediaPipe Tasks 官方隐私说明指出，任务输入（例如图像/视频）在设备端处理，不会发送到 Google 服务器；同一说明也提及性能和使用统计信息。项目因此只声明本面板不上传视频帧，不宣称运行时完全没有外部网络请求或统计通信。具体行为应以部署时固定的 SDK 版本和隐私说明为准。

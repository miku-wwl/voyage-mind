# Volume V — Agent Learning and Training

> 区分 prompt 优化、CPU policy learning、Agent Lightning rollout 与模型权重训练，不要用同一个“学习”标签覆盖不同证据。

# Chapter 19 — DSPy and Prompt Optimization

![DSPy/GEPA 有界提示优化实验](../../../manual/diagrams/18-dspy-gepa.png)


DSPy 把任务接口表达为 Signature/Module，把评估标准表达为 metric，再在样本上搜索 prompt/program 变体。有效优化需要正确标签、预先定义 metric、train/dev separation、完整调用与成本记录，以及独立 held-out evaluation。更高的开发分数不自动代表泛化提升。

VoyageMind 的 dspy_optimization.py 连接任务样本、候选和 evaluator。总计执行 122 次模型请求；b1 有标签问题，b2 是有效试点，26例 validation baseline 与 candidate 都为 0.9201，最终 prompt 未改变。真实结论是本试点没有测得优化收益。Lab 13 读取冻结的标签修正、协议与候选结果，用本地代码复算，不发新请求。

### DSPy/GEPA 优化的是程序指令，不是模型权重

DSPy 将任务签名、模块、metric 和 optimizer 组合起来；GEPA 可利用错误轨迹和文字反馈提议新的 instructions，再用训练/验证数据筛选候选。它不是自动证明泛化的魔法：候选搜索次数、metric 是否泄漏答案、训练例覆盖和 validation 选择规则都会影响结果。

VoyageMind 的 DSPy 试点实际产生122次模型请求。b1 因标签问题不能作为有效优化结论；b2 完成了有效小规模优化试点，baseline=0.9201、candidate=0.9201，最终选择未改变 prompt。应准确说“本次 pilot 未测得指标收益”，不能说 GEPA 普遍无效，也不能把请求数当成独立任务数或独立样本量。没有发生 LLM weight update。

复核 b1/b2 时逐项读取 data label、prompt version、metric、candidate trace、验证集得分、selected prompt 和 usage ledger。要求指标实现可复现，并先保证标签处理正确，再解释分数。若用同一批样本既提候选又报告最终效果，结果只能叫开发集表现，不能声称独立泛化。

**Lab 13：**只读取冻结结果和 ledger；画出“初始指令 → candidate → validation → selected prompt”的链路。该 Lab 不启动 DSPy optimizer，不新增 API 请求。将 DSPy prompt optimization 与参数微调分成两条不同证据链。

**常见故障：**评估标签错误、只看最好候选、metric 让模型看到 gold answer、把 prompt 文本改变当作效果提升。正确的结果可以是 unchanged prompt；停止优化也是研究决定。

**官方参考：**[DSPy GEPA optimizer guide](https://dspy.ai/learn/optimization/optimizers/) · [GEPA API overview](https://dspy.ai/api/optimizers/GEPA/overview/)

# Chapter 20 — Reward Design and CPU Policy Learning

![奖励的观测分量、硬约束门和归一化流程](../../../manual/diagrams/21-reward-design.svg)

Reward 是指标设计而非模型训练。项目把独立任务成功、硬约束、预算、时间、路线、偏好、工具效率、成本与 replanning 组件纳入一个版本化标量；缺失组件不应造假为零分。硬约束违规被设计为不可补偿的硬门。Lab 14 使用 CPU 合成环境复核这个奖励合同以及后续策略学习结果。

### Reward Design 与 CPU 合成环境

Reward 把多个可测结果压成一个学习信号，必须先决定哪些维度不可互相抵消。VoyageMind 的 compute_reward 将 observed components 规范化到 [0,1]，按当前可观察组件重算权重平均，再映射到 [-1,1]；

硬门代码来自 backend/app/learning/reward.py：

~~~~python
if hard_violation:
    value = -1.0
    gate = "HARD_CONSTRAINT_VIOLATION"
elif not candidate_available and task_requires_candidate:
    value = min(value, -0.25)
    gate = "NO_CANDIDATE_PLAN"
~~~~

先计算已观察分量的加权分数，再由 hard gate 覆盖，因此 reward 不会让“节省一次工具”补偿硬约束违规。hard constraint violation 会直接把 reward 设为 -1 并关闭 hard gate。没有观测到的组件不应伪造成0分，而是从 active weight 中排除。

一个简化规则是：
\[
R = 2\left(\frac{\sum_{i\in observed}w_i s_i}{\sum_{i\in observed}w_i}\right)-1.
\]
但如果发现硬约束违规，则覆盖为 \(R=-1\)。因此提高工具效率或用户偏好得分不能补偿超出每日驾驶上限。Reward Version、component values、hard gate 和数据模式都随结果保存，后续才能解释政策学了什么。

LinUCB V3 在CPU模拟环境中：180个train episodes、80个evaluation episodes、6个动作、48个参数、180次 policy updates。固定 Hybrid 成功率92.50%、reward 0.701261、hard violation 7.50%；learned LinUCB 成功率96.25%、reward 0.749319、hard violation 3.75%，但资源成本更高。这是合成环境描述性提升，不能推成真实LLM泛化。另一个experience-guided执行研究 reward 0.699111，低于no-experience 0.728536和frozen LinUCB 0.752580，真实退化结果也必须保留。

**实验：**Lab 14 检查 reward 的每个 component 如何从 evaluation metrics 派生。手工构造一条 hard violation，确认硬门覆盖加权分；再用 NOT_TESTED 的指标确认没有输出伪分数。

**风险：**代理指标会被策略钻空子，resource penalty 可能令系统节省工具却不完成任务。冻结 reward 后要另设独立评估，检查 hard violations、unknown、正确不可行和成本。

**官方参考：**[Vowpal Wabbit contextual bandit overview](https://vowpalwabbit.org/docs/vowpal_wabbit/python/latest/tutorials/python_Contextual_bandits_and_Vowpal_Wabbit.html) · 项目实现：backend/app/learning/reward.py

# Chapter 21 — Contextual Bandit and LinUCB

![LinUCB CPU 策略更新过程](../../../manual/diagrams/19-policy-learning.png)


Contextual bandit 为每种策略维护可更新的条件 reward 模型。VoyageMind 使用 6 个动作和 8 维 context 进行 CPU 试验；数据和评价均是合成环境，不能因此声称优化 DeepSeek 或训练 LLM。公式、矩阵更新和一次手算见本章后半部分。Lab 14 的 180 次更新证据与 Chapter 20 的奖励设计共同构成复核路径。

### Disjoint LinUCB：公式、代码和一步手算

每个动作 a 各自维护一个设计矩阵和 reward 向量：
\[
A_a=\lambda I+\sum_{t:a_t=a}x_t x_t^T,\qquad
b_a=\sum_{t:a_t=a}r_t x_t.
\]
岭回归参数为 \(\hat\theta_a=A_a^{-1}b_a\)。对当前上下文 x，策略最大化
\[
UCB_a(x)=x^T\hat\theta_a+\alpha\sqrt{x^TA_a^{-1}x}.
\]
第一项是预测 reward，第二项是不确定度奖励，alpha 控制探索。VoyageMind 的 context vector 有8维，动作之间使用 disjoint 参数，不会共享统计证据。

源码把公式拆成均值、置信项与动作记录：

~~~~python
weights = _solve(state.matrix, state.reward_vector)
inverse_context = _solve(state.matrix, vector)
mean = _dot(vector, weights)
confidence = math.sqrt(max(0.0, _dot(vector, inverse_context)))
scores.append({
    "action": action,
    "estimated_reward": mean,
    "exploration_bonus": self.alpha * confidence,
    "upper_confidence_bound": mean + self.alpha * confidence,
})
~~~~

它调用小型线性方程求解，不显式构造 \(A^{-1}\)，可减少数值误差。update 对被选中的 action 累积 \(b_a \mathrel{+}= r x\) 与 \(A_a \mathrel{+}=xx^T\)，并验证 context dimension、有限值和 reward 范围。源码：backend/app/learning/contextual_bandit.py:46-87。

**一步手算：**一维 context x=1、ridge=1、alpha=0.6且尚无观测时，A=1、b=0，预测值为0、不确定度为1，UCB=0.6。某动作观测 reward=0.5 后，更新为 A=2、b=0.5；下次该动作预测均值0.25、不确定度约0.707、UCB约0.674，而未观测动作仍是0.6。该例仅解释公式，不是 VoyageMind 的 V3 结果。

**实验：**Lab 14 用确定性训练数据实际运行参数更新；记录 action、context、reward 和更新前后 A/b。再单独冻结 policy，在eval split运行，不允许在线更新eval策略。

**研究边界：**V3在合成任务上的改进与更高资源开销并存；没有对真实DeepSeek policy、权重或未见旅行分布做更新/验证。Bandit选择策略与LLM训练是不同机制。

**官方参考：**[Vowpal Wabbit contextual bandits tutorial](https://vowpalwabbit.org/docs/vowpal_wabbit/python/latest/tutorials/python_Contextual_bandits_and_Vowpal_Wabbit.html) · 源码：backend/app/learning/contextual_bandit.py:16-117

# Chapter 22 — Agent Lightning and Advanced Training

![Agent Lightning 轨迹与训练门槛](../../../manual/diagrams/20-lightning-production.png)


Agent Lightning 将 agent rollout 与训练器、轨迹转换及可训练 policy 解耦。一次运行产生的 tool events、状态迁移和 reward 只是观察数据；训练还要求模型采样 token 与行为策略概率、训练资格审查、优化器步数和可复核 checkpoint。不能将一个 JSON handoff 或一条奖励事件称作模型学习。

VoyageMind 把最小化训练轨迹交给 handoff contract，但当前真实 native rollout 明确 training_eligible=false。生产系统只记录了14个 native event、3个 tool event、1个 reward event，IS_TRAIN=false、optimizer steps=0、LLM weight updates=0。这个结果证明 integration event 进入了可审计路径，不证明 VERL 训练运行过。

未来实验必须在独立、兼容的 CUDA/VERL/vLLM 环境内执行，固定基础模型版本/许可证、数据 split 与 reward，确认无轨迹外传；训练后保存 base/after weights SHA、trainer log、实际 optimizer steps、资源费用和独立封存评价。当前训练 roadmap 只是方案，不是已验证的可运行 recipe。

### Native Rollout 不是 Native Optimization

Agent Lightning 训练链路需要具备训练资格的模型交互轨迹、token IDs/行为策略 log probabilities、reward、trainer backend、optimizer step 和 checkpoint。VoyageMind 的 handoff builder 把 TRAIN 记录与离线可评分的观测转换成最小事件，但明确返回 training_eligible=false；token IDs 与 log probabilities 未捕获、fixture 轨迹不适合被当作真实训练材料。

历史 native live rollout 共14 native events、3 tool events、1 reward event；

handoff builder 对外明确标记：

~~~~python
"training_eligible": False,
"training_exclusion_reasons": [
    "TOKEN_IDS_AND_LOG_PROBABILITIES_NOT_CAPTURED",
    ...
],
"native_agent_lightning_payload": False,
~~~~

它是隐私最小化的事件摘要，不是原生训练器负载。此区分在代码返回值里，而不只是报告措辞。源码：backend/app/learning/agent_lightning.py:56-85。training eligible=false、IS_TRAIN=false、optimizer steps=0、LLM weight updates=0。这是一项真实 integration/trace 证据，不能改写成“原生训练已完成”。Rollout说明 agent runtime 产生了可追踪事件；training说明 optimizer 实际更新模型权重，是不同状态和证据。

高级训练计划固定上游 Agent Lightning v1.0.3 作为兼容性调查基线，建议在单独环境测试 Python/CUDA/VERL/vLLM；待用基础模型、模型许可证、训练/开发/封存测试划分、reward 规则、optimizer step、checkpoint hash 和独立前后评估都冻结后再申请未来 campaign。当前本机 GPU/CUDA 状态未经确认；未安装大训练堆栈；本轮没有下载模型、调用云资源或产生训练费用。

**成功声明门槛：**trainer log中optimizer steps >0；产生可读取checkpoint；base与trained checkpoint SHA 不同；训练集与sealed evaluation不可混淆；同一冻结harness评估before/after；列出成本、GPU时长和清理证据。缺少任意关键材料，都只能说 deferred/not executed。

**Lab 15：**本地只验证 handoff contract 和已保存rollout，断言training_eligible=false；不启动VERL、不连接外部tracker、不拉取模型权重。

**官方参考：**[Agent Lightning v1.0 docs](https://github.com/microsoft/agent-lightning/tree/v1.0.3/docs) · [v1.0.3 release](https://github.com/microsoft/agent-lightning/releases/tag/v1.0.3)

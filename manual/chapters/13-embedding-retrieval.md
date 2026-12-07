# 第 13 章　Embedding 检索

## 原理、动机与图

Embedding 把文本映射到向量空间，再以余弦相似度等函数检索语义相关记录。它可补足词面检索，却不天然知道事实真假、时间有效性或用户授权；向量分数需要与精确字段、来源、时效过滤和人工定义的相关集共同使用。

![本地 Embedding 检索边界](../diagrams/13-embedding.png)

## VoyageMind 的执行流程

`app/memory/embeddings.py` 使用固定 revision 的小型 ONNX Sentence Transformer，本地生成 384 维向量；`context.py` 结合结构化键、词法匹配与 embedding 分数，最多取 Top-2，且设最低相似度阈值。没有可用 ONNX 运行时或模型文件时，路径应返回受控错误，不发云端 embedding 请求。

源码：`backend/app/memory/embeddings.py`、`backend/app/memory/context.py`、`backend/scripts/evaluate_memory_embeddings_offline.py`。

## 代码导读

查看 `_cosine_similarity`、`_top_embedding_ids` 和 `EMBEDDING_TOP_K=2`。模型版本、revision、维度和 ONNX 文件 SHA 被写入结果，避免静默替换模型。向量检索只排序允许读取的记录，不决定用户偏好优先级。

## 零费用 Lab

运行 `uv run python scripts/evaluate_memory_embeddings_offline.py --help` 核对选项，再按帮助中的固定本地 fixture 输出路径运行；对照 `MEMORY_EMBEDDING_OFFLINE_DIAGNOSTIC_V1.json` 的 retrieval precision/recall。模型从本机缓存加载，不产生 hosted embedding 请求。

## 证据、失败与适用范围

小型三场景诊断中 Hybrid/Embedding 条件的平均 precision 与 recall 为 1.0；词法、结构化与无记忆基线低于 1.0。样本极小且用项目合成记忆，结果不能证明真实用户查询泛化。适用于规模适中、语义表达有变化的偏好检索；不适用于用相似度判定真伪或代替 SQL 权限过滤。

**参考**：[Sentence-BERT](https://arxiv.org/abs/1908.10084)、[RAG](https://arxiv.org/abs/2005.11401)。

本归档只含公共 PCBBench 训练题/OSE 开发题在本次研究中的教师、学生轨迹、评分和 SFT 选样索引。
teacher/episodes: 保留失败：state、trace、result，以及符合资格时的 sample。
student-dev/episodes: 学生逐次对话、评分与完成记录；最终汇总在 per-episode-results.json。
sft/selection.json: 实际训练选样和监督 token 数，不含权重。
不含模型权重、凭据、低层 HTTP 记录、涉密文件或 120 道正式测试题。

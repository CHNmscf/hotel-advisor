"""离线证据管道 (Phase H)

通过 Search API 批量采集公开评价信息，经 LLM 提炼、清洗去重、
质量打分后入库 ChromaDB，为 Review Agent 在线检索提供高质量证据。
"""

"""领域层：业务服务与领域模型。

目录约定（继承 customer_rag 的教训）：领域模型（术语/身份键）在这里以 dataclass/pydantic
收口，图/库的具体读写走 `graph` 与 `db`，业务服务不 import 具体驱动。
"""

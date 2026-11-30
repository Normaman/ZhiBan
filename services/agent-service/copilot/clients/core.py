"""通过 Spring Core 查询业务事实；Python Agent 不直接持有拼多多连接器。"""


class AgentBusinessClient:
    """Agent 工具使用的 Spring 内部 API 客户端，并校验响应店铺范围。"""

    def __init__(self, core, shop_id):
        """复用 Runtime 创建的 HTTP 客户端，并固定本实例所属店铺。"""
        self.core = core
        self.shop_id = shop_id

    async def products(self):
        """请求当前店铺商品列表，确认响应仍属于当前店铺后返回商品数组。"""
        response = await self.core.post("/internal/v1/agent-tools/products", timeout=70)
        response.raise_for_status()
        result = response.json()
        if result.get("shop_id") != self.shop_id or not isinstance(result.get("products"), list):
            raise RuntimeError("PLATFORM_PRODUCT_SCOPE_MISMATCH")
        return result["products"]

    async def product_detail(self, goods_id):
        """向 Spring 请求指定商品详情，并检查响应范围和数据结构。"""
        response = await self.core.post(
            "/internal/v1/agent-tools/product-detail",
            json={"goods_id": goods_id},
            timeout=70,
        )
        response.raise_for_status()
        result = response.json()
        if result.get("shop_id") != self.shop_id or not isinstance(result.get("detail"), dict):
            raise RuntimeError("PLATFORM_PRODUCT_SCOPE_MISMATCH")
        return result["detail"]

    async def order_detail(self, order_id, buyer_ref):
        """向 Spring 请求订单详情；订单号和已核验买家引用一起传递。"""
        response = await self.core.post(
            "/internal/v1/agent-tools/order-detail",
            json={"order_id": order_id, "buyer_ref": buyer_ref},
            timeout=70,
        )
        response.raise_for_status()
        result = response.json()
        if result.get("shop_id") != self.shop_id or not isinstance(result.get("order"), dict):
            raise RuntimeError("PLATFORM_ORDER_SCOPE_MISMATCH")
        return result["order"]

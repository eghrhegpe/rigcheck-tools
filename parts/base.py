class Part:
    """一个部位 = 一组骨 + 一条认领规则 + 一条链内权重规则 + 一份允许骨集。"""
    name = "part"
    prefix = None          # 认领后写进 part 字典的标签前缀（默认 name）
    def bones(self, ctx):  # [(bone, head, tail, parent)]
        return []
    def prep(self, bm, light):
        """几何预处理（加环/切缝），在认领之前执行；默认不动。"""
        return False
    def claim(self, ctx, taken):
        return {}
    def weight(self, ctx, i, sub, W):
        pass
    def allowed(self, ctx):
        return set()

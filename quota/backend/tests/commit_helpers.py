"""preview_commit 的纯函数测试替身：本层只读 DB 行的少数属性。"""
class Row:
    def __init__(self, **kw):
        self.id = kw.pop("id", None)
        self.budget_type = kw.pop("budget_type", "construction")
        self.supply_type = kw.pop("supply_type", "甲供材料")
        self.equipment_category = kw.pop("equipment_category", "一")
        for k, v in kw.items():
            setattr(self, k, v)

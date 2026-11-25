<!-- EXAMPLE OUTPUT on synthetic material; not a formal case result -->
# Paragraph-by-paragraph comparison / 逐段对照

Part A maps every paragraph of the new text to its source paragraphs with a verbatim quote. Part B accounts for every source paragraph (used / compressed / dropped, with reason).

## Part A. New text -> source

### D1 (heading)

> # 给钢铁穿“锌外衣”：盐雾试验里少掉六成重量


### D2

> 钢铁生锈会一点点“吃掉”材料。研究者给24块小钢片刷上富锌涂层（ZRC，一种含大量锌粉的防锈漆），放进中性盐雾试验（NSS，把样品放进充满盐雾的箱子里加速生锈）箱中连续500 h。

Sources: EX-P002
- D2.2 <- EX-P002: "We tested a zinc-rich coating (ZRC) on 24 steel coupons in a neutral salt spray (NSS) chamber for 500 h."

### D3

> 结果是：与没刷涂层的对照钢片相比，刷了涂层的钢片平均少损失62%的质量，每组各12块。 研究者认为，这种涂层可能延长钢件的使用寿命。

Sources: EX-P002
- D3.1 <- EX-P002: "Coated coupons lost on average 62% less mass than uncoated controls (n = 12 per group)."

### D4

> 不过要注意：盐雾试验是一种加速试验，结果不能直接换算成户外能用多少年；涂层厚度在60到80 um之间波动，也可能影响结果。 这项研究还没有做真实户外暴露测试。

Sources: EX-P004
- D4.1 <- EX-P004: "Coating thickness varied between 60 and 80 um, which could affect the result."

## Part B. Source -> new text

| source id | section | excerpt | status in new text | reason |
|---|---|---|---|---|
| EX-P001 | Title | A zinc-rich coating slows corrosion of steel coupons in salt spray (synthetic example) | not drawn on | no number or tag in the new text links to it (background or detail left out; reviewer: confirm nothing essential was lo… |
| EX-P002 | Abstract | We tested a zinc-rich coating (ZRC) on 24 steel coupons in a neutral salt spray (NSS) cha… | used in D2, D3 |  |
| EX-P003 | Methods | Coupons measured 75 x 150 mm. Mass loss was measured after removing corrosion products ac… | not drawn on | no number or tag in the new text links to it (background or detail left out; reviewer: confirm nothing essential was lo… |
| EX-P004 | Discussion | Salt spray is an accelerated test; its results do not translate directly into years of ou… | used in D4 |  |

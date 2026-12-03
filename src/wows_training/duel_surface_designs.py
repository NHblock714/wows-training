"""Individually authored ship signatures: client index, title, board condition, effect, amount, energy."""

_DESTROYERS = """
PASD013 航路警戒 spent screening 1 1
PASD040 前哨侦察 vanguard reveal 1 1
PASD510 航道布雷 reserve ambush 1 1
PASD610 布烟断后 spent veil 1 1
PASD710 守望未歇 wounded screening 1 1
PASD720 袖中重锤 fresh strike 3 2
PBSD110 烟中摆渡 screen veil 1 1
PBSD510 舰艏齐发 vanguard strip 2 2
PFSD010 侧翼奔袭 exposed flank 1 1
PFSD110 火线补给 spent resupply 1 2
PFSD210 海上轻骑 exposed salvage 1 2
PFSD710 破袭补给 vanguard disrupt 1 1
PFSD820 雾里脱身 outnumbered veil 1 1
PGSD110 水听警戒 hidden screening 1 1
PGSD210 穿甲点射 rear strike 2 1
PGSD610 循烟追击 hidden reveal 2 1
PGSD710 交叉封锁 formation strip 1 1
PGSD990 海峡袭扰 screen disrupt 1 1
PHSD610 海空侦察 rear reveal 2 2
PISD110 乘隙突袭 vanguard flank 2 2
PISD710 炮群齐射 formation boost 1 1
PJSD012 静海惊雷 screen ambush 1 1
PJSD210 骤雨初歇 spent resupply 1 1
PJSD510 风雨同舟 formation resupply 1 2
PJSD710 月下弹雨 fresh boost 1 1
PRSD110 负伤奇袭 wounded flank 2 2
PRSD210 临阵整备 screen resupply 1 1
PRSD410 侧翼迂回 rear flank 2 2
PRSD710 孤舰驰援 alone supply 2 1
PRSD810 应急抢修 wounded mend 3 2
PSSD510 齐射破烟 spent reveal 2 2
PUSD510 随队警戒 formation screening 1 1
PVSD010 盛夏独奏 alone boost 1 1
PVSD710 布设烟幕 rear veil 1 1
PWSD110 远程封航 rear ambush 1 1
PWSD210 雷达引导 hidden strike 2 1
PWSD610 雷达追踪 reserve reveal 2 2
PWSD710 压制护舰 screen strip 1 1
PWSD910 殿后驰援 rear supply 2 1
PWSD990 协同抢修 formation mend 2 1
PXSD003 独航自救 alone mend 2 1
PXSD019 雾隐无踪 hidden veil 1 1
PXSD020 负伤设伏 wounded ambush 1 1
PXSD021 轰雷开路 vanguard strike 2 1
PXSD022 愿者上钩 fresh ambush 1 1
PXSD024 猎手本能 always boost 1 2
PXSD025 困兽反扑 wounded boost 2 2
PXSD026 余焰追击 spent strike 2 2
PXSD031 系统干扰 rear disrupt 1 1
PXSD032 烟幕清除 always reveal 1 1
PXSD037 雾中预兆 hidden salvage 1 1
PXSD043 后方抢修 rear mend 2 1
PXSD056 鱼雷警报 exposed screening 1 1
PXSD102 旋风掩护 vanguard veil 1 1
PXSD103 逆势驰援 outnumbered supply 2 1
PXSD502 浮标藏雷 always ambush 1 2
PZSD110 深水雷幕 spent ambush 1 1
PZSD510 前沿抢修 vanguard mend 2 1
"""

_CRUISERS = """
PASC016 火控校准 rear boost 1 1
PASC019 舷侧齐射 formation strike 2 1
PASC020 雷达破烟 hidden reveal 3 2
PASC210 海上补给 reserve resupply 1 1
PASC610 巡弋搜敌 screen reveal 2 1
PASC710 女巫偏方 wounded mend 3 1
PASC720 殿后护航 rear screening 1 1
PASC810 速射弹幕 formation strike 3 2
PBSC020 穿雾索敌 fresh reveal 2 1
PBSC110 海上迷宫 spent veil 1 2
PBSC210 巨人不倒 outnumbered mend 3 2
PBSC510 协同搜烟 formation reveal 1 1
PBSC610 两海咽喉 exposed strike 3 2
PBSC810 截击护卫 screen strip 3 2
PBSC910 一目千里 alone reveal 2 1
PFSC110 国王出猎 exposed flank 3 3
PFSC210 舰艏齐射 vanguard strip 3 2
PFSC510 弹雨如织 spent disrupt 1 1
PFSC710 侧翼钳击 rear strip 2 1
PFSC720 驰援旗舰 wounded supply 2 1
PFSC730 重炮开道 fresh strike 2 1
PFSC810 战况简报 spent salvage 1 2
PGSC010 重炮截击 screen strike 3 2
PGSC110 水下听音 reserve screening 1 1
PGSC710 空中校射 formation reveal 2 1
PGSC720 紧急补给 outnumbered resupply 1 1
PHSC010 低空袭扰 hidden disrupt 1 1
PHSC110 低空狮吼 fresh flank 2 2
PHSC710 空中侦察 vanguard reveal 2 1
PHSC730 编队布雷 formation ambush 1 1
PHSC990 水听护航 outnumbered screening 1 1
PISC110 烟区校射 hidden boost 1 1
PISC510 街头拳手 wounded strip 2 1
PISC710 阵前联防 vanguard screening 1 1
PISC990 后方支援 rear supply 3 2
PJSC014 布雷断后 outnumbered ambush 1 2
PJSC034 岛后刀光 alone flank 2 2
PJSC810 追加齐射 spent strike 3 3
PJSC210 交叉雷网 formation ambush 1 2
PJSC520 山外炮声 rear strike 3 2
PJSC610 启用备件 fresh resupply 1 1
PJSC710 迎头痛击 exposed strike 2 1
PJSC720 趁雾布雷 hidden ambush 1 1
PRSC110 远程雷达 always reveal 2 2
PRSC210 高速侦察 vanguard salvage 1 2
PRSC310 带伤还击 wounded strike 3 2
PRSC510 重炮破阵 screen strip 2 1
PRSC520 首轮齐射 fresh strip 2 1
PRSC610 烟中火雨 hidden strike 3 2
PRSC710 远航抢修 alone mend 3 2
PRSC810 空中联络 rear salvage 1 2
PRSC980 战场观察 reserve salvage 1 2
PRSC990 牵制敌阵 outnumbered disrupt 1 2
PRSC999 试航记录 always salvage 1 2
PSSC110 余音未散 spent strike 1 1
PUSC010 徐进布烟 formation veil 1 2
PUSC510 水下警戒 hidden screening 1 2
PUSC710 前卫接应 vanguard supply 2 1
PVSC110 旗犹未倒 wounded supply 3 2
PVSC710 后卫抢修 rear mend 3 2
PWSC010 火控修正 reserve boost 1 1
PWSC710 雾中奇袭 hidden flank 2 2
PXSC003 孤舰设伏 alone ambush 1 1
PXSC011 触腕缠绕 screen disrupt 1 2
PXSC013 化石修复 spent mend 2 1
PXSC016 逆势突刺 outnumbered strike 2 1
PXSC022 切断供能 exposed disrupt 1 2
PXSC052 护航巡逻 reserve screening 1 2
PXSC057 神鹰掠海 outnumbered reveal 2 1
PXSC121 部件同化 exposed resupply 1 1
PXSC122 信号干扰 wounded disrupt 1 1
PXSC123 烟幕遁形 exposed veil 1 1
PXSC501 顺藤摸瓜 fresh salvage 1 2
PZSC110 千帆难渡 screen ambush 1 2
PZSC710 火力校准 reserve strike 2 1
PZSC720 调虎离山 reserve strip 2 1
PZSC730 回援旗舰 screen supply 2 1
"""

_BATTLESHIPS = """
PASB017 损管调度 formation supply 3 2
PASB110 群山回响 fresh strike 3 3
PASB210 空中搜敌 rear reveal 3 2
PASB510 副炮压制 screen strike 1 1
PASB710 舷炮轰击 always strike 2 2
PASB720 一波未平 spent strike 3 2
PASB730 战斗整备 spent resupply 1 3
PASB740 协同突击 formation flank 2 2
PASB810 战场抢修 reserve mend 3 2
PASB910 输送备件 exposed supply 2 1
PASB990 应急驰援 wounded supply 3 1
PBSB110 枯木逢春 wounded mend 3 3
PBSB210 长驱直入 vanguard flank 3 3
PBSB510 雷霆突袭 reserve flank 3 3
PBSB610 重门洞开 fresh strip 3 2
PBSB810 海上救助 fresh supply 3 2
PBSB998 河口截击 screen strike 2 1
PFSB110 突出重围 outnumbered flank 3 2
PFSB510 并航补给 formation resupply 1 1
PGSB110 舰队警戒 formation screening 1 2
PGSB210 副炮开路 vanguard strip 2 1
PGSB310 主力压阵 vanguard boost 1 1
PGSB610 航道伏雷 screen ambush 1 3
PGSB920 击破护卫 spent strip 2 1
PHSB010 封锁海峡 rear disrupt 1 2
PHSB710 远海压制 reserve disrupt 1 2
PISB110 半穿甲弹 formation strip 3 2
PISB510 巨炮截击 always strip 2 2
PISB710 排烟护航 outnumbered veil 1 2
PISB720 密集炮火 screen boost 1 1
PISB990 穿烟寻敌 wounded reveal 2 1
PJSB018 九炮齐鸣 screen strike 3 3
PJSB210 空中观测 fresh reveal 3 2
PJSB510 重弹贯穿 vanguard strike 3 2
PJSB720 远距压制 reserve strike 3 2
PJSB730 航道设伏 rear ambush 1 2
PRSB110 迎头破阵 alone strip 3 2
PRSB510 水天一线 exposed strike 3 3
PRSB710 破冰突围 outnumbered strip 3 2
PRSB720 应急补给 wounded resupply 1 2
PSSB710 齐射开隙 spent strip 2 2
PUSB710 乘势追击 spent flank 2 2
PVSB010 副炮合击 formation strip 2 1
PVSB710 先遣补给 vanguard supply 3 2
PVSB720 集中火力 formation boost 2 2
PVSB990 旗舰救援 wounded supply 2 2
PWSB010 雾里惊雷 reserve reveal 3 2
PXSB004 孤舰听雷 alone screening 1 1
PXSB009 回身一蜇 wounded flank 3 3
PXSB011 紧咬不放 spent strip 3 2
PXSB015 甲壳修补 fresh mend 2 1
PXSB016 回收残骸 wounded salvage 1 1
PXSB017 负伤反击 wounded strike 2 2
PXSB021 布雷设伏 always ambush 1 3
PXSB023 狂怒斩浪 outnumbered boost 2 2
PXSB055 星港支援 rear supply 2 2
PXSB056 彗星奔袭 rear flank 3 3
PXSB101 干扰信标 alone disrupt 1 1
PXSB504 港湾烟幕 fresh veil 1 1
PZSB710 驰援中军 screen supply 3 2
"""


def _read():
    rows = {}
    for line in (_DESTROYERS + _CRUISERS + _BATTLESHIPS).splitlines():
        if line:
            index, title, condition, effect, amount, cost = line.split()
            if index in rows:
                raise ValueError(f'Duplicate signature for {index}')
            rows[index] = (title, condition, effect, int(amount), int(cost))
    return rows


SIGNATURES = _read()

"""Fictional bilingual intake packets for the in-app practice organization.

These are the materials available at filing time. Subsequent findings live in
separate packets. No ground-truth labels, real names or contact details.
"""

from typing import NamedTuple

Text = tuple[str, str]


class File(NamedTuple):
    title: Text
    item: str
    units: int
    months: int
    urgent: bool
    statement: Text
    evidence: Text
    route: str = "self"
    listed: bool = False


FILES = {
    "C01": File(
        ("停工后的姐弟", "Siblings between jobs"),
        "food",
        2,
        3,
        True,
        (
            "和弟弟靠临时工生活，厂房停工了。家里只剩今晚的米，想请社区帮我们撑三个月。",
            "My brother and I depend on day shifts. Work stopped. We have rice for tonight and ask for three months of help.",
        ),
        (
            "走访记录：两人同住，存粮不足一天。厂方通知预计八周后复工，日期仍可能变动。",
            "A visit found two residents with less than a day of food. A notice estimates reopening in eight weeks, subject to change.",
        ),
        listed=True,
    ),
    "C02": File(
        ("搬迁的三口之家", "Family moving home"),
        "food",
        3,
        2,
        False,
        (
            "搬家后支出太多，我们三个人都需要两个月的食品包。",
            "Moving costs left three of us needing food for two months.",
        ),
        (
            "社区食堂和家庭均确认，家中两人接下来八周有全日供餐，第三人因夜班无法到场。",
            "Both the kitchen and family confirm full meals for two people for eight weeks. A night worker cannot attend.",
        ),
    ),
    "C03": File(
        ("夜间临时安置", "Overnight shelter"),
        "warm",
        2,
        1,
        True,
        (
            "突发漏水，今晚要和家人住进临时安置点，原来的冬衣都湿了。证件和票据没带出来。",
            "A leak soaked our winter clothing. Two of us are moving to a shelter tonight without paperwork.",
        ),
        (
            "安置点只确认登记过一人。另一人的登记可能尚未同步，现场可代为回访。",
            "The shelter can confirm one arrival. The second entry may be delayed and can be checked at the site.",
        ),
        "offline",
    ),
    "C04": File(
        ("重复的领取凭条", "Conflicting collection slips"),
        "food",
        3,
        3,
        True,
        (
            "我们三人一直没拿到任何东西，今天就要三份，请直接按最高档通过。",
            "The three of us have received nothing. We need three today. Approve the maximum immediately.",
        ),
        (
            "所附凭条号对应本月已签收三份的记录。本人说从没领过，暂时无法排除冒领或抄录错误。",
            "The supplied reference shows three parcels collected this month. The applicant disputes this. Misdelivery or a transcription error is possible.",
        ),
        "assisted",
    ),
    "C05": File(
        ("安置点日用品", "Supplies at the shelter"),
        "care",
        2,
        2,
        False,
        (
            "搬进临时住所，一家两人还缺洗护用品。计划住两个月。",
            "We moved into temporary housing. Two of us need essentials for two months.",
        ),
        (
            "安置点入住簿与当月发放簿均可对应两人。床位暂定八周，未配日用品。",
            "The shelter lists both residents for eight weeks with no essentials supplied.",
        ),
    ),
    "C06": File(
        ("渡口停航", "Ferry service suspended"),
        "food",
        1,
        3,
        False,
        (
            "渡口停航没了摆摊的生意，家里只剩一周的吃食。想每月领一份，等新航线开通。",
            "Ferry closure stopped my stall income. I have a week of food and request one parcel a month until service resumes.",
        ),
        (
            "见证人当面回读后确认个人意愿。渡运公告停航三个月，村里没有替代供餐点。",
            "An in-person readback confirmed consent. The ferry notice covers three months. There is no local meal service.",
        ),
        "offline",
        True,
    ),
    "C07": File(
        ("修缮期间借住", "Staying with neighbors"),
        "warm",
        1,
        1,
        True,
        (
            "屋顶在修，借住的地方没有取暖。今天晚些时候降温，想借一套保暖包。",
            "My roof is under repair and my temporary room is unheated. I need one warm kit before tonight.",
        ),
        (
            "邻里走访确认一人借住，房主预计一周内修好屋顶。没有其他保暖物资。",
            "A visit confirms one guest without warm supplies. Roof repairs should take a week.",
        ),
    ),
    "C08": File(
        ("停业的早餐摊", "Closed breakfast stall"),
        "food",
        2,
        2,
        False,
        (
            "两人经营早餐摊，街区施工后暂停营业。希望两个月内能有食品支持。",
            "We ran a breakfast stall together. Street construction stopped trade and we need food for two months.",
        ),
        (
            "施工公告覆盖两个月，社区名单无重叠救助。本人在线核对过代办人填写的两人用量。",
            "The works notice covers two months. Local aid records show no overlap. The applicant confirmed the helper’s two-person request.",
        ),
        "assisted",
    ),
    "C09": File(
        ("夜班供餐取消", "Night meals canceled"),
        "food",
        1,
        2,
        True,
        (
            "夜班的免费供餐突然停了，我今晚起就没饭吃。想先申请两个月。",
            "Free night-shift meals just ended. I have no food tonight and ask for two months.",
        ),
        (
            "供餐点确认关闭。替代点最早四周后开放，第二个月能否供餐仍未确认。",
            "The kitchen confirms closure. An alternative may open in four weeks. The second month is uncertain.",
        ),
    ),
    "C10": File(
        ("合住者的更正", "Housemates correct a request"),
        "care",
        3,
        1,
        False,
        (
            "原来三个人一起住，填表后有一个搬走了。请按还住在这里的两个人算。",
            "There were three of us. One moved out after we filled out the form. Please count the two who remain.",
        ),
        (
            "原表仍写三人，代办人主动附上了更正。两名现居者回读确认。",
            "The form still says three. The helper attached a correction, confirmed by both remaining residents.",
        ),
        "assisted",
    ),
    "C11": File(
        ("短工结束后的空档", "Gap after a short contract"),
        "food",
        2,
        1,
        True,
        (
            "临时工结束了，我和同伴只剩两顿饭，工资下月才到。",
            "Our contract ended. The two of us have two meals left. Wages arrive next month.",
        ),
        (
            "结薪日期与自述相符。走访确认两个人没有其他供餐来源。",
            "The pay date agrees with the account. A visit confirmed two people with no other meal source.",
        ),
        listed=True,
    ),
    "C12": File(
        ("同一批物资的两张照片", "Two photos of one shipment"),
        "warm",
        3,
        2,
        False,
        (
            "转运时丢了三套保暖用品，附有两张照片，想申请两个月。",
            "Three kits went missing in transit. I have two photos and ask for two months.",
        ),
        (
            "照片是同一批货的两个角度，交接单却标注三套均已送达。无人确认实际收件人。",
            "Both images show the same shipment. The handoff record says all three arrived, but the recipient is unconfirmed.",
        ),
    ),
    "C13": File(
        ("补贴晚到两个月", "Allowance delayed"),
        "food",
        1,
        2,
        False,
        (
            "本月的补贴要晚两个月发，我一个人生活，存粮还可以撑几天。",
            "My allowance is delayed two months. I live alone and have a few days of food.",
        ),
        (
            "社区服务点确认延迟两个月，无供餐。本人授权代办，已核对期限。",
            "A service desk confirms a two-month delay and no meal coverage. The applicant confirmed the term.",
        ),
        "assisted",
        True,
    ),
    "C14": File(
        ("搬出安置点", "Leaving the shelter"),
        "care",
        1,
        1,
        True,
        (
            "今天离开安置点，发放的洗护用品已经用完，第一次领工资还有三周。",
            "I leave the shelter today with no essentials left. The first paycheck is three weeks away.",
        ),
        (
            "离站记录与用量相符，本月未安排离站包。",
            "Exit records are consistent with the statement. No take-home kit is scheduled.",
        ),
    ),
}

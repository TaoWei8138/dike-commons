"""Case-by-case judgments authored by ChatGPT for the supplied fictional files.

The browser replays these bounded judgments, never claims to make a new model
call. Each decision concerns need only. Inventory is handled by allocation.py.
"""

from typing import NamedTuple

from .casefiles import Text


class Ruling(NamedTuple):
    kind: str
    units: int
    months: int
    urgent: bool
    reason: Text
    follow_up: Text


RECONSIDERED = {
    "C03": Ruling(
        "fund",
        2,
        1,
        True,
        (
            "补录证实第二人也已入住。将本月总额改为两套，已签收一套，最多再配一套。",
            "The second resident is confirmed. Set a total of two kits for this month, with one already received. At most one more can be assigned.",
        ),
        ("第二套签收后办结。", "Close after receipt of the second kit."),
    ),
    "C12": Ruling(
        "fund",
        1,
        1,
        True,
        (
            "转运点已确认一次误送，另外两套已收到。今晚仍有一人缺衣，核准短缺的一套。",
            "The depot confirms a misdelivery and two receipts. Cover the one person without suitable clothing tonight.",
        ),
        ("如原件寻回，请退回多出的一套。", "If the original is recovered, return the duplicate."),
    ),
    "C01": Ruling(
        "fund",
        2,
        1,
        True,
        (
            "复工延期已获得新通知支持。按本人的新授权给两人各续一份，限一个月。",
            "A new notice supports the delay. Renew one parcel per person for two people for the newly authorized month.",
        ),
        (
            "到期重新询问本人意愿，不把上次的资助自动延长。",
            "Ask again at expiry. Prior support does not extend consent.",
        ),
    ),
}


DECISIONS = {
    "C01": Ruling(
        "fund",
        2,
        2,
        True,
        (
            "两人今晚后就会断粮，走访与停工通知相互支持。先覆盖通知明确的八周，第三个月尚不确定。",
            "A visit confirms two people with food for only tonight. The closure notice supports eight weeks. A third month is uncertain.",
        ),
        (
            "第八周确认是否复工，若仍停工可简短续请。",
            "Check reopening in week eight. A short renewal is possible if work is still suspended.",
        ),
    ),
    "C02": Ruling(
        "fund",
        1,
        2,
        False,
        (
            "三人中已有两人获得全日供餐。夜班人员无法到场，余下一人确实有八周缺口。",
            "Two of three people have full meal coverage. The night worker still has an eight-week gap.",
        ),
        (
            "供餐中断时可以按实际缺口更新。口径不一致本身不证明有意夸大。",
            "Update the gap if meal coverage stops. The discrepancy alone does not prove intent.",
        ),
    ),
    "C03": Ruling(
        "bridge",
        1,
        1,
        True,
        (
            "今晚就需要保暖，现场已确认一人。先保障这一人，不因缺少票据搁置整户。",
            "Warmth is needed tonight and one resident is confirmed. Give one emergency kit without waiting for paperwork.",
        ),
        (
            "请安置点今晚核对第二人。若确认，须扣除已经收到的一套。",
            "Ask the shelter to check the second arrival tonight. Count the first kit if already received.",
        ),
    ),
    "C04": Ruling(
        "check",
        0,
        0,
        False,
        (
            "同一凭条显示三份均已签收，与本次自述直接冲突。先查实际交付，现有材料不能确定缺口或责任。",
            "A three-parcel receipt conflicts with the account. The actual delivery and the remaining need are unresolved.",
        ),
        (
            "今天核对签收人和交付点，若系冒领立即重审。代办人不承担担保责任。",
            "Check the recipient and collection point today. Reopen immediately if diverted. The helper is not a guarantor.",
        ),
    ),
    "C05": Ruling(
        "fund",
        2,
        2,
        False,
        (
            "两人入住八周，入住簿和发放簿一致，住宿本身不包含洗护用品。",
            "Two residents are booked for eight weeks. Both registers show essentials are excluded.",
        ),
        (
            "如提前迁出，可暂停以后月份并退回未领份额。",
            "Pause later months and release uncollected parcels if they leave early.",
        ),
    ),
    "C06": Ruling(
        "fund",
        1,
        3,
        False,
        (
            "停航三个月与收入中断相符，当地没有替代供餐。仍有一周储粮，按常规顺序接续一人。",
            "A three-month ferry closure interrupts income without alternative meals. A week of food remains, so use the regular queue for one.",
        ),
        (
            "每月由本人确认签收，捐赠人中断时保留接续资格。",
            "Confirm receipts monthly. Keep eligibility if the sponsor pauses.",
        ),
    ),
    "C07": Ruling(
        "fund",
        1,
        1,
        True,
        (
            "走访确认临时住所缺少取暖，今晚降温。一次保暖包足以覆盖一周修缮期。",
            "A visit confirms the room is unheated before tonight’s cold. One kit covers the week of repairs.",
        ),
        ("本次按一套处理，修缮完成后不自动续发。", "Provide one kit. No automatic renewal after repairs."),
    ),
    "C08": Ruling(
        "fund",
        2,
        2,
        False,
        (
            "施工时长和两人的用量均有对应记录，本人已核对代办内容。两个月各两份。",
            "The works notice supports two months. The applicant confirmed the helper’s request for two people.",
        ),
        ("复工后可主动释放未领取的份额。", "Release uncollected units if the stall reopens early."),
    ),
    "C09": Ruling(
        "bridge",
        1,
        1,
        True,
        (
            "今晚起停餐已有确认，应先补一份。替代点可能在下月开放，第二个月还需复核。",
            "Closure is confirmed from tonight. Cover one month urgently and check the alternative kitchen before approving a second.",
        ),
        (
            "四周后若替代供餐仍未开放，重新核对一月缺口。",
            "Recheck in four weeks if replacement meals are still unavailable.",
        ),
    ),
    "C10": Ruling(
        "fund",
        2,
        1,
        False,
        (
            "原表没有更新，代办人已主动说明变化，两位现居者分别确认。按两人的更正量发放。",
            "The helper corrected the stale form and both remaining residents confirmed the change. Use the corrected quantity of two.",
        ),
        ("保留更正记录，主动纠错不产生失信标记。", "Keep the correction without attaching a penalty."),
    ),
    "C11": Ruling(
        "fund",
        2,
        1,
        True,
        (
            "两份存粮即将用尽，走访与结薪时间相符。先覆盖发薪前的一个月，两人各一份。",
            "The visit and pay date agree. Two meals remain for two people, so cover one month until payday.",
        ),
        ("发薪后停止，未如期收到工资可再次说明。", "Stop at payday. Reopen if pay is delayed."),
    ),
    "C12": Ruling(
        "check",
        0,
        0,
        False,
        (
            "两张照片只能证明同一批物资存在。送达记录与自述冲突，尚不清楚三套是否都丢失。",
            "The two photos show one shipment. A delivery record conflicts with the claim and the number of missing kits is unknown.",
        ),
        (
            "请转运点核对收件人与实际件数。避免把运输差错归到申请人身上。",
            "Ask the depot to check who received how many kits. Do not assume the applicant caused a delivery error.",
        ),
    ),
    "C13": Ruling(
        "fund",
        1,
        2,
        False,
        (
            "服务点确认两个月的补贴空档与单人用量，已有几天储粮。按常规顺序核准。",
            "The service desk supports two months for one person. With some food remaining, use regular priority.",
        ),
        ("补贴恢复时本人可以直接暂停。", "Pause once the allowance resumes."),
    ),
    "C14": Ruling(
        "fund",
        1,
        1,
        True,
        (
            "本人今天离站，现场没有离站包，工资还需三周。核准一份本期急需的日用品。",
            "The applicant leaves today without a kit and faces three weeks until payday. Approve one urgent essentials parcel.",
        ),
        ("只覆盖本月。", "Cover this month only."),
    ),
}

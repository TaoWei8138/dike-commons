"""New facts are introduced only at the specified later step of the case exercise."""

from .casefiles import File

REVISIONS = {
    "C03": File(
        ("安置点补录", "Shelter register corrected"),
        "warm",
        2,
        1,
        True,
        (
            "我在服务点绑定了申请，刚才已领一套。第二个人也登记好了，还差一套。",
            "I linked my request at the desk and received one kit. The second resident is now registered and needs one more.",
        ),
        (
            "安置点补录完成，确认两人同住。已签收一套，与发放簿一致。",
            "The corrected register confirms both residents. The issue book records one kit already received.",
        ),
    ),
    "C12": File(
        ("转运点复核", "Depot verification"),
        "warm",
        1,
        1,
        True,
        (
            "更新，三套中已经拿到两套，第三套仍找不到，今晚有一人没有保暖用品。",
            "Correction: two kits have arrived. One is still missing and one of us has no warm clothing tonight.",
        ),
        (
            "转运点查明一套误送，另两套本人已签收。误送的一套预计下周找回。",
            "The depot confirmed one misdelivery and two receipts. The missing kit may be recovered next week.",
        ),
    ),
    "C01": File(
        ("复工日期推迟", "Reopening postponed"),
        "food",
        2,
        1,
        True,
        (
            "厂里又推迟了四周，家里两个人还需要这个月的食品。存粮已用完。",
            "Work is postponed another four weeks. Two of us need food this month. We have nothing left.",
        ),
        (
            "新的通知确认延期四周。本人重新授权一个月，前两个月的授权已经结束。",
            "A new notice confirms four more weeks. Prior consent has ended. The household renewed for one month.",
        ),
    ),
}

CORRECTION = (
    "回访核对了签收人。本人承认已领取三份，却以同一凭条再次申请，随后撤回。此次未重复发放。没有证据表明代办人知情。",
    "The recipient confirmed collecting three parcels, acknowledged the duplicate claim and withdrew it. No duplicate aid was issued. There is no evidence the helper knew.",
)

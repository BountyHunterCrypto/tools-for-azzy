package dev.venice.radiabridge.cmf

/** (cmd1, cmd2) pairs from the community Watch Pro 2 spec. */
data class Op(val a: Int, val b: Int) {
    val key: Int get() = (a shl 16) or b
}

object CmfOps {
    val TIME = Op(0xFFFF, 0x8004)
    val AUTH_PAIR_REQ = Op(0xFFFF, 0x8047)
    val AUTH_PAIR_REPLY = Op(0xFFFF, 0x0048)
    val AUTH_PHONE_NAME = Op(0xFFFF, 0x8049)
    val AUTH_WATCH_MAC = Op(0xFFFF, 0x0049)
    val AUTH_NONCE_REQ = Op(0xFFFF, 0x804B)
    val AUTH_NONCE_REPLY = Op(0xFFFF, 0x004C)
    val AUTH_CONFIRM_REQ = Op(0xFFFF, 0x804D)
    val AUTH_CONFIRM_REPLY = Op(0xFFFF, 0x0004)
    val AUTH_FAILED = Op(0xFFFF, 0xA061)
    val NOTIFY = Op(0x0065, 0x0001)
    val FIND_WATCH = Op(0x005D, 0x0001)
    val MUSIC_SET = Op(0xFFFF, 0x905C)
    val MUSIC_BUTTON = Op(0xFFFF, 0xA05D)
    val CONTACTS_SET = Op(0x00D5, 0x0001)
    val WEATHER_SET = Op(0xFFFF, 0x906B)
}

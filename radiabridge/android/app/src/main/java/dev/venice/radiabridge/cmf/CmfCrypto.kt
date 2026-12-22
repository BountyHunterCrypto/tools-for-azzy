package dev.venice.radiabridge.cmf

object CmfCrypto {
    fun sign(rnd: ByteArray, secret: ByteArray) = CmfFrame.sha256(rnd, secret)
    fun authKey(rnd1: ByteArray, rnd2: ByteArray, secret: ByteArray) =
        CmfFrame.sha256(rnd1, rnd2, secret).copyOf(16)
    fun sessionKey(nonce: ByteArray, authKey: ByteArray) =
        CmfFrame.sha256(nonce, authKey).copyOf(16)
}

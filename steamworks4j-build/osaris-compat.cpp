/**
 * osaris-compat.cpp -- the 17 `SteamNetworkingSocketsNative` functions that
 * Eden Crafters' patched steamworks4j 1.9.0 expects but upstream never had.
 *
 * The Java contract comes from the game's own classes:
 *
 *   SteamNetworkingSocketsNative (package-private, 17 static natives)
 *   SteamNetworkingSocketsCallback.onConnectionStatusChanged(int, long, int, int)
 *   SteamNetworkingMessage { public byte[] payload; public int connectionHandle; }
 *
 * Everything is a thin wrapper over Valve's `ISteamNetworkingSockets`; the
 * socket/poll-group bookkeeping lives in the game's Java layer. Link with:
 *   -Wl,-soname,libsteamworks4j64.so -Wl,-rpath,'$ORIGIN' -lsteam_api
 */
#include <jni.h>
#include <vector>
#include <steam_api.h>
#include "SteamCallbackAdapter.h"

#define OSARIS_EXPORT extern "C" JNIEXPORT

class OsarisNetworkingCallback : public SteamCallbackAdapter {
public:
    explicit OsarisNetworkingCallback(JNIEnv* env, jobject callback)
        : SteamCallbackAdapter(env, callback)
        , m_StatusChanged(this, &OsarisNetworkingCallback::onStatusChanged) {}

    ~OsarisNetworkingCallback() override = default;

    STEAM_CALLBACK(OsarisNetworkingCallback, onStatusChanged,
                   SteamNetConnectionStatusChangedCallback_t, m_StatusChanged);
};

void OsarisNetworkingCallback::onStatusChanged(
        SteamNetConnectionStatusChangedCallback_t* callback) {
    invokeCallback({
        callVoidMethod(env, "onConnectionStatusChanged", "(IJII)V",
            (jint) callback->m_hConn,
            (jlong) callback->m_info.m_identityRemote.GetSteamID().ConvertToUint64(),
            (jint) callback->m_eOldState,
            (jint) callback->m_info.m_eState);
    });
}

OSARIS_EXPORT jlong JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingSocketsNative_createCallback(
        JNIEnv* env, jclass, jobject callback) {
    auto* adapter = new OsarisNetworkingCallback(env, callback);
    return (jlong) adapter;
}

OSARIS_EXPORT void JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingSocketsNative_initRelayNetworkAccess(
        JNIEnv*, jclass) {
    SteamNetworkingUtils()->InitRelayNetworkAccess();
}

OSARIS_EXPORT jint JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingSocketsNative_getRelayNetworkStatus(
        JNIEnv*, jclass) {
    SteamRelayNetworkStatus_t details = {};
    return (jint) SteamNetworkingUtils()->GetRelayNetworkStatus(&details);
}

OSARIS_EXPORT jint JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingSocketsNative_connectP2P(
        JNIEnv*, jclass, jlong steamID, jint virtualPort) {
    SteamNetworkingIdentity identity;
    identity.SetSteamID(CSteamID((uint64) steamID));
    HSteamNetConnection connection =
        SteamNetworkingSockets()->ConnectP2P(identity, virtualPort, 0, nullptr);
    return (jint) connection;
}

OSARIS_EXPORT jint JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingSocketsNative_createListenSocketP2P(
        JNIEnv*, jclass, jint virtualPort) {
    return (jint) SteamNetworkingSockets()->CreateListenSocketP2P(virtualPort, 0, nullptr);
}

OSARIS_EXPORT jint JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingSocketsNative_acceptConnection(
        JNIEnv*, jclass, jint connection) {
    return (jint) SteamNetworkingSockets()->AcceptConnection(
        (HSteamNetConnection) connection);
}

OSARIS_EXPORT jboolean JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingSocketsNative_closeConnection(
        JNIEnv*, jclass, jint connection, jint reason, jboolean linger) {
    return SteamNetworkingSockets()->CloseConnection(
        (HSteamNetConnection) connection, reason, nullptr, linger == JNI_TRUE)
        ? JNI_TRUE
        : JNI_FALSE;
}

OSARIS_EXPORT jboolean JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingSocketsNative_closeListenSocket(
        JNIEnv*, jclass, jint socket) {
    return SteamNetworkingSockets()->CloseListenSocket((HSteamListenSocket) socket)
        ? JNI_TRUE
        : JNI_FALSE;
}

OSARIS_EXPORT jint JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingSocketsNative_sendMessageToConnection(
        JNIEnv* env, jclass, jint connection, jobject data, jint size, jint flags) {
    void* address = env->GetDirectBufferAddress(data);
    if (address == nullptr) {
        return (jint) k_EResultInvalidParam;
    }
    int64 messageNumber = 0;
    EResult result = SteamNetworkingSockets()->SendMessageToConnection(
        (HSteamNetConnection) connection, address, (uint32) size, flags, &messageNumber);
    return (jint) result;
}

namespace {

jclass messageClass(JNIEnv* env) {
    return env->FindClass("com/codedisaster/steamworks/SteamNetworkingMessage");
}

/** Wraps up to `maxMessages` native messages in the game's Java objects. */
int wrapMessages(JNIEnv* env, SteamNetworkingMessage_t** messages, int count,
                 jobjectArray out, jint maxMessages) {
    if (count <= 0 || out == nullptr) {
        return 0;
    }
    jclass clazz = messageClass(env);
    if (clazz == nullptr) {
        for (int i = 0; i < count; i++) {
            messages[i]->Release();
        }
        return 0;
    }
    jmethodID constructor = env->GetMethodID(clazz, "<init>", "()V");
    jfieldID payloadField = env->GetFieldID(clazz, "payload", "[B");
    jfieldID connectionField = env->GetFieldID(clazz, "connectionHandle", "I");
    if (constructor == nullptr || payloadField == nullptr || connectionField == nullptr) {
        for (int i = 0; i < count; i++) {
            messages[i]->Release();
        }
        env->DeleteLocalRef(clazz);
        return 0;
    }
    int wrapped = 0;
    for (int i = 0; i < count && i < (int) maxMessages; i++) {
        SteamNetworkingMessage_t* message = messages[i];
        jbyteArray payload = env->NewByteArray((jsize) message->m_cbSize);
        env->SetByteArrayRegion(payload, 0, (jsize) message->m_cbSize,
                                (const jbyte*) message->m_pData);
        jobject object = env->NewObject(clazz, constructor);
        env->SetObjectField(object, payloadField, payload);
        env->SetIntField(object, connectionField, (jint) message->m_conn);
        env->SetObjectArrayElement(out, i, object);
        env->DeleteLocalRef(object);
        env->DeleteLocalRef(payload);
        message->Release();
        wrapped++;
    }
    // Release anything the caller's array could not hold.
    for (int i = wrapped; i < count; i++) {
        messages[i]->Release();
    }
    env->DeleteLocalRef(clazz);
    return wrapped;
}

} // namespace

OSARIS_EXPORT jint JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingSocketsNative_receiveMessagesOnConnection(
        JNIEnv* env, jclass, jint connection, jobjectArray out, jint maxMessages) {
    if (maxMessages <= 0) {
        return 0;
    }
    std::vector<SteamNetworkingMessage_t*> messages((size_t) maxMessages, nullptr);
    int count = SteamNetworkingSockets()->ReceiveMessagesOnConnection(
        (HSteamNetConnection) connection, messages.data(), maxMessages);
    return wrapMessages(env, messages.data(), count, out, maxMessages);
}

OSARIS_EXPORT jint JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingSocketsNative_flushMessages(
        JNIEnv*, jclass, jint connection) {
    return (jint) SteamNetworkingSockets()->FlushMessagesOnConnection(
        (HSteamNetConnection) connection);
}

OSARIS_EXPORT jint JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingSocketsNative_createPollGroup(
        JNIEnv*, jclass) {
    return (jint) SteamNetworkingSockets()->CreatePollGroup();
}

OSARIS_EXPORT jboolean JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingSocketsNative_destroyPollGroup(
        JNIEnv*, jclass, jint pollGroup) {
    return SteamNetworkingSockets()->DestroyPollGroup((HSteamNetPollGroup) pollGroup)
        ? JNI_TRUE
        : JNI_FALSE;
}

OSARIS_EXPORT jboolean JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingSocketsNative_setConnectionPollGroup(
        JNIEnv*, jclass, jint connection, jint pollGroup) {
    return SteamNetworkingSockets()->SetConnectionPollGroup(
        (HSteamNetConnection) connection, (HSteamNetPollGroup) pollGroup)
        ? JNI_TRUE
        : JNI_FALSE;
}

OSARIS_EXPORT jint JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingSocketsNative_receiveMessagesOnPollGroup(
        JNIEnv* env, jclass, jint pollGroup, jobjectArray out, jint maxMessages) {
    if (maxMessages <= 0) {
        return 0;
    }
    std::vector<SteamNetworkingMessage_t*> messages((size_t) maxMessages, nullptr);
    int count = SteamNetworkingSockets()->ReceiveMessagesOnPollGroup(
        (HSteamNetPollGroup) pollGroup, messages.data(), maxMessages);
    return wrapMessages(env, messages.data(), count, out, maxMessages);
}

OSARIS_EXPORT jint JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingSocketsNative_initAuthentication(
        JNIEnv*, jclass) {
    return (jint) SteamNetworkingSockets()->InitAuthentication();
}

OSARIS_EXPORT jint JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingSocketsNative_getAuthenticationStatus(
        JNIEnv*, jclass) {
    SteamNetAuthenticationStatus_t details = {};
    return (jint) SteamNetworkingSockets()->GetAuthenticationStatus(&details);
}


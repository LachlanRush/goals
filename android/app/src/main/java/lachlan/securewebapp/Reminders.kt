package lachlan.securewebapp

import android.Manifest
import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.security.KeyChain
import android.util.Log
import android.webkit.CookieManager
import org.json.JSONArray
import org.json.JSONObject
import java.net.Socket
import java.net.URL
import java.security.Principal
import java.security.PrivateKey
import java.security.cert.X509Certificate
import java.util.concurrent.Executors
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.X509ExtendedKeyManager

/**
 * The day plan's reminders, as this phone's own alarms, so nothing goes through a push service.
 *
 * The site's /reminders.json says what's to come today and tomorrow. It's fetched when the page asks (it loaded, or the
 * plan changed) and about every 15 minutes, which is how a plan made on the PC gets here. Without a connection the alarms
 * from the last fetch stay.
 */
object Reminders {
    private const val TAG = "Reminders"
    private const val CHANNEL = "reminders"
    private const val JOB = 1
    private const val PERIOD = 15 * 60 * 1000L
    private val io = Executors.newSingleThreadExecutor()

    private fun prefs(c: Context) = c.getSharedPreferences("reminders", Context.MODE_PRIVATE)

    fun sync(c: Context, done: () -> Unit = {}) {
        val app = c.applicationContext
        io.execute {
            try {
                set(app, JSONArray(fetch(app)))
            } catch (e: Exception) {
                Log.w(TAG, "not updated: $e")
            } finally {
                done()
            }
        }
    }

    /** Keeps fetching in the background, also after a restart. */
    fun keepInSync(c: Context) {
        val jobs = c.getSystemService(JobScheduler::class.java)
        if (jobs.getPendingJob(JOB) != null) return
        jobs.schedule(JobInfo.Builder(JOB, ComponentName(c, SyncJob::class.java))
            .setPeriodic(PERIOD).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPersisted(true).build())
    }

    /** Alarms don't survive a restart or an update: set the last ones fetched again. */
    fun restore(c: Context) = set(c, saved(c))

    private fun saved(c: Context) = JSONArray(prefs(c).getString("list", "[]"))

    @Synchronized
    private fun set(c: Context, list: JSONArray) {
        val alarms = c.getSystemService(AlarmManager::class.java)
        for (r in saved(c).items()) alarms.cancel(alarm(c, r))
        prefs(c).edit().putString("list", list.toString()).apply()
        val exact = Build.VERSION.SDK_INT < 31 || alarms.canScheduleExactAlarms()
        for (r in list.items()) {
            val at = r.getLong("at")
            if (at <= System.currentTimeMillis()) continue
            if (exact) alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, alarm(c, r))
            else alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, alarm(c, r))
        }
    }

    private fun JSONArray.items() = (0 until length()).map { getJSONObject(it) }

    /** The id is in the URI, which is what tells one alarm from another. */
    private fun alarm(c: Context, r: JSONObject): PendingIntent = PendingIntent.getBroadcast(c, 0,
        Intent(c, ReminderReceiver::class.java).setData(Uri.fromParts("reminder", r.getString("id"), null))
            .putExtra("title", r.getString("title")).putExtra("text", r.getString("text")).putExtra("path", r.getString("path")),
        PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)

    fun show(c: Context, alarm: Intent) {
        if (!allowed(c)) return
        val id = alarm.data.toString()
        val manager = c.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel(CHANNEL, "Reminders", NotificationManager.IMPORTANCE_HIGH))
        val open = PendingIntent.getActivity(c, 0, Intent(c, MainActivity::class.java).setData(alarm.data)
            .putExtra(MainActivity.PATH, alarm.getStringExtra("path")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        manager.notify(id, 0, Notification.Builder(c, CHANNEL).setSmallIcon(R.drawable.ic_reminder)
            .setContentTitle(alarm.getStringExtra("title")).setContentText(alarm.getStringExtra("text"))
            .setCategory(Notification.CATEGORY_REMINDER).setContentIntent(open).setAutoCancel(true).build())
    }

    fun allowed(c: Context) = Build.VERSION.SDK_INT < 33 ||
        c.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

    // ---- fetching, signed in the way the pages are: their cookies, and the certificate chosen for them ----

    private fun fetch(c: Context): String {
        val cookies = CookieManager.getInstance()
        val ssl = SSLContext.getInstance("TLS").apply { init(arrayOf(Certificate(c)), null, null) }.socketFactory
        var url = URL(URL(BuildConfig.START_URL), "/reminders.json")
        repeat(8) {
            check(MainActivity.ours(Uri.parse(url.toString()))) { "sent to ${url.host}" }
            val conn = url.openConnection() as HttpsURLConnection
            try {
                conn.sslSocketFactory = ssl
                conn.instanceFollowRedirects = false
                conn.connectTimeout = 15000
                conn.readTimeout = 15000
                conn.setRequestProperty("Accept", "application/json")
                cookies.getCookie(url.toString())?.let { conn.setRequestProperty("Cookie", it) }
                val code = conn.responseCode
                conn.headerFields.filterKeys { it.equals("Set-Cookie", ignoreCase = true) }.values.flatten()
                    .forEach { cookies.setCookie(url.toString(), it) }
                if (code in 300..399) {
                    url = URL(url, conn.getHeaderField("Location") ?: error("$code without a place to go"))
                    return@repeat
                }
                check(code == 200 && conn.contentType.orEmpty().startsWith("application/json")) { "$code ${conn.contentType}" }
                return conn.inputStream.bufferedReader().readText()
            } finally {
                conn.disconnect()
            }
        }
        error("too many redirects")
    }

    /** Answers with the certificate picked in MainActivity, if there is one. */
    private class Certificate(c: Context) : X509ExtendedKeyManager() {
        private val alias = MainActivity.certificate(c)
        private val key: PrivateKey? = alias?.let { KeyChain.getPrivateKey(c, it) }
        private val chain: Array<X509Certificate>? = alias?.let { KeyChain.getCertificateChain(c, it) }
        override fun chooseClientAlias(types: Array<out String>?, issuers: Array<out Principal>?, socket: Socket?) =
            alias.takeIf { key != null && chain != null }
        override fun getClientAliases(type: String?, issuers: Array<out Principal>?) = alias?.let { arrayOf(it) }
        override fun getPrivateKey(alias: String?) = key
        override fun getCertificateChain(alias: String?) = chain
        override fun getServerAliases(type: String?, issuers: Array<out Principal>?): Array<String>? = null
        override fun chooseServerAlias(type: String?, issuers: Array<out Principal>?, socket: Socket?): String? = null
    }
}

/** An alarm going off. */
class ReminderReceiver : BroadcastReceiver() {
    override fun onReceive(c: Context, intent: Intent) = Reminders.show(c, intent)
}

/** The phone restarted, or the app was updated. */
class RestoreReceiver : BroadcastReceiver() {
    override fun onReceive(c: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED || intent.action == Intent.ACTION_MY_PACKAGE_REPLACED) Reminders.restore(c)
    }
}

class SyncJob : JobService() {
    override fun onStartJob(params: JobParameters): Boolean {
        Reminders.sync(this) { jobFinished(params, false) }
        return true
    }

    override fun onStopJob(params: JobParameters) = false
}

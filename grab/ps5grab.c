// ps5grab: PS5 Remote Play goruntusunu (libchiaki, chiaki-ng v1.10.1) stdout'a ham Annex-B olarak verir.
// Alt komutlar: discover, register, wake, stream. Sozlesme: ../SOZLESME.md bolum 1.
// Akislar chiaki-ng cli/src/{discover,wakeup}.c ve gui/src/{qmlbackend,streamsession}.cpp'den alindi.

#include <chiaki/common.h>
#include <chiaki/log.h>
#include <chiaki/base64.h>
#include <chiaki/discovery.h>
#include <chiaki/regist.h>
#include <chiaki/session.h>

#include <json-c/json.h>

#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <getopt.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static ChiakiLog g_log;
static int g_verbose = 0;

static void log_cb(ChiakiLogLevel level, const char *msg, void *user)
{
	(void)user;
	// libchiaki'nin varsayilan log'u stdout'a yazar; stdout yalniz video icin, log hep stderr'e.
	fprintf(stderr, "[%c] %s\n", chiaki_log_level_char(level), msg);
}

static void usage(FILE *f)
{
	fprintf(f,
		"Kullanim: ps5grab [-v] <komut> [secenekler]\n"
		"\n"
		"  discover [--host IP] [--timeout SN]\n"
		"      Agdaki konsollari bulur; satir basina JSON: {\"host\",\"name\",\"state\":\"ready|standby\"}.\n"
		"      --host verilmezse 255.255.255.255'e yayin yapar. Varsayilan sure 2 sn.\n"
		"  register --host IP --account-id BASE64 --pin 12345678 --out data/regist.json\n"
		"      PS5'e bu cihazi kaydeder (PS5: Ayarlar > Sistem > Uzaktan Oynatma > Cihazi Bagla).\n"
		"  wake --host IP --regist data/regist.json\n"
		"      Bekleme modundaki PS5'i uyandirir.\n"
		"  stream --host IP --regist data/regist.json [--res 720|1080] [--fps 30|60]\n"
		"      stdout: ham H.264 Annex-B. stderr: ilk satir 'CODEC h264', sonra log.\n"
		"      Ses atilir, kumanda girdisi gonderilmez. Kopmada cikis kodu != 0.\n"
		"\n"
		"  -v  ayrintili libchiaki logu\n");
}

/* ---------- yardimcilar ---------- */

static void hex_encode(const uint8_t *in, size_t n, char *out)
{
	for(size_t i = 0; i < n; i++)
		sprintf(out + i * 2, "%02x", in[i]);
}

static int hex_decode(const char *in, uint8_t *out, size_t n)
{
	if(!in || strlen(in) != n * 2)
		return -1;
	for(size_t i = 0; i < n; i++)
	{
		unsigned int b;
		if(sscanf(in + i * 2, "%2x", &b) != 1)
			return -1;
		out[i] = (uint8_t)b;
	}
	return 0;
}

typedef struct
{
	char host[64];
	char regist_key[CHIAKI_SESSION_AUTH_SIZE];
	uint8_t rp_key[0x10];
} Regist;

// 0 = tamam, 1 = dosya yok, 2 = bozuk
static int regist_load(const char *path, Regist *r)
{
	if(access(path, F_OK) != 0)
		return 1;
	json_object *root = json_object_from_file(path);
	if(!root)
		return 2;
	json_object *o;
	int rc = 2;
	memset(r, 0, sizeof(*r));
	if(json_object_object_get_ex(root, "host", &o))
		snprintf(r->host, sizeof(r->host), "%s", json_object_get_string(o));
	if(json_object_object_get_ex(root, "regist_key", &o)
		&& hex_decode(json_object_get_string(o), (uint8_t *)r->regist_key, sizeof(r->regist_key)) == 0
		&& json_object_object_get_ex(root, "rp_key", &o)
		&& hex_decode(json_object_get_string(o), r->rp_key, sizeof(r->rp_key)) == 0)
		rc = 0;
	json_object_put(root);
	return rc;
}

static int need_regist(const char *path, Regist *r)
{
	if(!path)
	{
		fprintf(stderr, "--regist gerekli (bkz. --help)\n");
		return 2;
	}
	int rc = regist_load(path, r);
	if(rc == 1)
		fprintf(stderr, "Kayit dosyasi yok: %s. Once 'ps5grab register' calistirin.\n", path);
	else if(rc == 2)
		fprintf(stderr, "Kayit dosyasi bozuk: %s (regist_key/rp_key eksik). 'ps5grab register' ile yeniden olusturun.\n", path);
	return rc ? 2 : 0;
}

static void sleep_ms(long ms)
{
	struct timespec ts = { ms / 1000, (ms % 1000) * 1000000L };
	nanosleep(&ts, NULL);
}

/* ---------- discover ---------- */

#define MAX_HOSTS 16
static char found_hosts[MAX_HOSTS][64];
static int found_count = 0;

static void discover_cb(ChiakiDiscoveryHost *h, void *user)
{
	(void)user;
	if(!h->host_addr)
		return;
	for(int i = 0; i < found_count; i++)
		if(strcmp(found_hosts[i], h->host_addr) == 0)
			return;
	if(found_count >= MAX_HOSTS)
		return;
	snprintf(found_hosts[found_count++], sizeof(found_hosts[0]), "%s", h->host_addr);

	const char *state = h->state == CHIAKI_DISCOVERY_HOST_STATE_READY ? "ready"
		: h->state == CHIAKI_DISCOVERY_HOST_STATE_STANDBY ? "standby" : "unknown";
	json_object *o = json_object_new_object();
	json_object_object_add(o, "host", json_object_new_string(h->host_addr));
	json_object_object_add(o, "name", json_object_new_string(h->host_name ? h->host_name : ""));
	json_object_object_add(o, "state", json_object_new_string(state));
	printf("%s\n", json_object_to_json_string_ext(o, JSON_C_TO_STRING_PLAIN));
	fflush(stdout);
	json_object_put(o);
}

static int cmd_discover(int argc, char **argv)
{
	const char *host = "255.255.255.255";
	double timeout = 2.0;
	static struct option opts[] = {
		{ "host", required_argument, 0, 'h' },
		{ "timeout", required_argument, 0, 't' },
		{ "help", no_argument, 0, 'H' },
		{ 0 }
	};
	int c;
	while((c = getopt_long(argc, argv, "", opts, NULL)) != -1)
	{
		if(c == 'h') host = optarg;
		else if(c == 't') timeout = atof(optarg);
		else if(c == 'H') { usage(stdout); return 0; }
		else { usage(stderr); return 2; }
	}

	struct sockaddr_in addr = { 0 };
	addr.sin_family = AF_INET;
	if(inet_pton(AF_INET, host, &addr.sin_addr) != 1)
	{
		fprintf(stderr, "Gecersiz IPv4 adresi: %s\n", host);
		return 2;
	}

	ChiakiDiscovery discovery;
	if(chiaki_discovery_init(&discovery, &g_log, AF_INET) != CHIAKI_ERR_SUCCESS)
	{
		fprintf(stderr, "Discovery soketi acilamadi (UDP 9303-9319 dolu olabilir).\n");
		return 1;
	}
	ChiakiDiscoveryThread thread;
	if(chiaki_discovery_thread_start(&thread, &discovery, discover_cb, NULL) != CHIAKI_ERR_SUCCESS)
	{
		chiaki_discovery_fini(&discovery);
		fprintf(stderr, "Discovery thread baslatilamadi.\n");
		return 1;
	}

	ChiakiDiscoveryPacket packet = { 0 };
	packet.cmd = CHIAKI_DISCOVERY_CMD_SRCH;
	// PS5 (9302) ve PS4 (987) sorgusu; her biri 3 kez, UDP kaybina karsi.
	for(int i = 0; i < 3; i++)
	{
		packet.protocol_version = CHIAKI_DISCOVERY_PROTOCOL_VERSION_PS5;
		addr.sin_port = htons(CHIAKI_DISCOVERY_PORT_PS5);
		chiaki_discovery_send(&discovery, &packet, (struct sockaddr *)&addr, sizeof(addr));
		packet.protocol_version = CHIAKI_DISCOVERY_PROTOCOL_VERSION_PS4;
		addr.sin_port = htons(CHIAKI_DISCOVERY_PORT_PS4);
		chiaki_discovery_send(&discovery, &packet, (struct sockaddr *)&addr, sizeof(addr));
		sleep_ms((long)(timeout * 1000) / 3);
	}

	chiaki_discovery_thread_stop(&thread);
	chiaki_discovery_fini(&discovery);

	if(found_count == 0)
	{
		fprintf(stderr, "Konsol bulunamadi (%s, UDP 9302/987). PS5 kapali (tam kapali, bekleme degil) ya da ag yayini engelli olabilir.\n", host);
		return 1;
	}
	return 0;
}

/* ---------- register ---------- */

static pthread_mutex_t g_mtx = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t g_cond = PTHREAD_COND_INITIALIZER;
static int g_regist_done = 0; // 1 basari, -1 hata
static ChiakiRegisteredHost g_registered;

static void regist_cb(ChiakiRegistEvent *ev, void *user)
{
	(void)user;
	pthread_mutex_lock(&g_mtx);
	if(ev->type == CHIAKI_REGIST_EVENT_TYPE_FINISHED_SUCCESS && ev->registered_host)
	{
		g_registered = *ev->registered_host;
		g_regist_done = 1;
	}
	else
		g_regist_done = -1;
	pthread_cond_broadcast(&g_cond);
	pthread_mutex_unlock(&g_mtx);
}

static int write_regist(const char *path, const char *host, const ChiakiRegisteredHost *h)
{
	char rk[sizeof(h->rp_regist_key) * 2 + 1], k[sizeof(h->rp_key) * 2 + 1], mac[18];
	hex_encode((const uint8_t *)h->rp_regist_key, sizeof(h->rp_regist_key), rk);
	hex_encode(h->rp_key, sizeof(h->rp_key), k);
	snprintf(mac, sizeof(mac), "%02x:%02x:%02x:%02x:%02x:%02x",
		h->server_mac[0], h->server_mac[1], h->server_mac[2], h->server_mac[3], h->server_mac[4], h->server_mac[5]);
	char nick[sizeof(h->server_nickname) + 1] = { 0 };
	memcpy(nick, h->server_nickname, sizeof(h->server_nickname));

	json_object *o = json_object_new_object();
	json_object_object_add(o, "host", json_object_new_string(host));
	json_object_object_add(o, "nickname", json_object_new_string(nick));
	json_object_object_add(o, "target", json_object_new_int(h->target));
	json_object_object_add(o, "mac", json_object_new_string(mac));
	json_object_object_add(o, "regist_key", json_object_new_string(rk));
	json_object_object_add(o, "rp_key", json_object_new_string(k));
	json_object_object_add(o, "rp_key_type", json_object_new_int64(h->rp_key_type));

	// Gizli anahtar: yalniz sahibi okuyabilsin.
	int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0600);
	int rc = 1;
	if(fd >= 0)
	{
		const char *s = json_object_to_json_string_ext(o, JSON_C_TO_STRING_PRETTY);
		size_t n = strlen(s);
		if(write(fd, s, n) == (ssize_t)n && write(fd, "\n", 1) == 1)
			rc = 0;
		close(fd);
	}
	if(rc)
		fprintf(stderr, "Kayit dosyasi yazilamadi: %s (%s)\n", path, strerror(errno));
	json_object_put(o);
	return rc;
}

static int cmd_register(int argc, char **argv)
{
	const char *host = NULL, *account = NULL, *pin = NULL, *out = NULL;
	static struct option opts[] = {
		{ "host", required_argument, 0, 'h' },
		{ "account-id", required_argument, 0, 'a' },
		{ "pin", required_argument, 0, 'p' },
		{ "out", required_argument, 0, 'o' },
		{ "help", no_argument, 0, 'H' },
		{ 0 }
	};
	int c;
	while((c = getopt_long(argc, argv, "", opts, NULL)) != -1)
	{
		if(c == 'h') host = optarg;
		else if(c == 'a') account = optarg;
		else if(c == 'p') pin = optarg;
		else if(c == 'o') out = optarg;
		else if(c == 'H') { usage(stdout); return 0; }
		else { usage(stderr); return 2; }
	}
	if(!host || !account || !pin || !out)
	{
		fprintf(stderr, "--host, --account-id, --pin ve --out gerekli (bkz. --help)\n");
		return 2;
	}
	if(strlen(pin) != 8 || strspn(pin, "0123456789") != 8)
	{
		fprintf(stderr, "PIN 8 haneli rakam olmali.\n");
		return 2;
	}

	ChiakiRegistInfo info;
	memset(&info, 0, sizeof(info));
	size_t acc_size = sizeof(info.psn_account_id);
	if(chiaki_base64_decode(account, strlen(account), info.psn_account_id, &acc_size) != CHIAKI_ERR_SUCCESS
		|| acc_size != CHIAKI_PSN_ACCOUNT_ID_SIZE)
	{
		fprintf(stderr, "Gecersiz --account-id: 8 bayt base64 olmali (ornek: AbCdEfGhIjk=).\n");
		return 2;
	}
	info.target = CHIAKI_TARGET_PS5_1;
	info.host = host;
	info.broadcast = false;
	info.psn_online_id = NULL;
	info.pin = (uint32_t)strtoul(pin, NULL, 10);
	info.console_pin = 0;
	info.holepunch_info = NULL;
	info.rudp = NULL;

	ChiakiRegist regist;
	if(chiaki_regist_start(&regist, &g_log, &info, regist_cb, NULL) != CHIAKI_ERR_SUCCESS)
	{
		fprintf(stderr, "Kayit baslatilamadi.\n");
		return 1;
	}
	pthread_mutex_lock(&g_mtx);
	while(!g_regist_done)
		pthread_cond_wait(&g_cond, &g_mtx);
	pthread_mutex_unlock(&g_mtx);
	chiaki_regist_fini(&regist);

	if(g_regist_done != 1)
	{
		fprintf(stderr, "Kayit basarisiz: PIN yanlis/suresi dolmus, account-id yanlis ya da PS5 'Cihazi Bagla' ekraninda degil.\n");
		return 1;
	}
	if(write_regist(out, host, &g_registered))
		return 1;
	fprintf(stderr, "Kayit tamam: %s\n", out);
	return 0;
}

/* ---------- wake ---------- */

static int cmd_wake(int argc, char **argv)
{
	const char *host = NULL, *path = NULL;
	static struct option opts[] = {
		{ "host", required_argument, 0, 'h' },
		{ "regist", required_argument, 0, 'r' },
		{ "help", no_argument, 0, 'H' },
		{ 0 }
	};
	int c;
	while((c = getopt_long(argc, argv, "", opts, NULL)) != -1)
	{
		if(c == 'h') host = optarg;
		else if(c == 'r') path = optarg;
		else if(c == 'H') { usage(stdout); return 0; }
		else { usage(stderr); return 2; }
	}
	Regist r;
	int rc = need_regist(path, &r);
	if(rc)
		return rc;
	if(!host)
		host = r.host;

	// Uyandirma kimligi = regist_key'in NUL'a kadarki kismi, hex sayi olarak (gui DiscoveryManager::SendWakeup).
	char key[sizeof(r.regist_key) + 1] = { 0 };
	memcpy(key, r.regist_key, sizeof(r.regist_key));
	char *end;
	errno = 0;
	uint64_t cred = strtoull(key, &end, 16);
	if(strlen(key) == 0 || strlen(key) > 8 || *end || errno)
	{
		fprintf(stderr, "Kayit dosyasindaki regist_key uyandirma icin gecersiz.\n");
		return 2;
	}
	ChiakiErrorCode err = chiaki_discovery_wakeup(&g_log, NULL, host, cred, true);
	if(err != CHIAKI_ERR_SUCCESS)
	{
		fprintf(stderr, "Uyandirma paketi gonderilemedi: %s\n", chiaki_error_string(err));
		return 1;
	}
	fprintf(stderr, "Uyandirma paketi gonderildi: %s (acilmasi ~20 sn surebilir; 'ps5grab discover' ile kontrol edin)\n", host);
	return 0;
}

/* ---------- stream ---------- */

static volatile sig_atomic_t g_signal = 0;
static int g_quit = 0;              // oturum bitti
static ChiakiQuitReason g_quit_reason = CHIAKI_QUIT_REASON_NONE;
static char g_quit_str[256];
static int g_write_failed = 0;
static int g_pin_requested = 0;
static unsigned long g_frames = 0;

static void on_signal(int s) { (void)s; g_signal = 1; }

static void wake_main(void)
{
	pthread_mutex_lock(&g_mtx);
	pthread_cond_broadcast(&g_cond);
	pthread_mutex_unlock(&g_mtx);
}

static bool video_cb(uint8_t *buf, size_t size, int32_t frames_lost, bool recovered, void *user)
{
	(void)frames_lost; (void)recovered; (void)user;
	if(g_write_failed)
		return true;
	if(fwrite(buf, 1, size, stdout) != size || fflush(stdout) != 0)
	{
		g_write_failed = 1;
		wake_main();
		return true;
	}
	if(g_frames++ == 0)
		fprintf(stderr, "Ilk kare alindi.\n");
	return true;
}

static void event_cb(ChiakiEvent *ev, void *user)
{
	(void)user;
	switch(ev->type)
	{
		case CHIAKI_EVENT_CONNECTED:
			fprintf(stderr, "Baglandi.\n");
			break;
		case CHIAKI_EVENT_LOGIN_PIN_REQUEST:
			// Konsol giris PIN'i acikken oturum bunu ister; etkilesimsiz calistigimiz icin desteklemiyoruz.
			pthread_mutex_lock(&g_mtx);
			g_pin_requested = 1;
			pthread_cond_broadcast(&g_cond);
			pthread_mutex_unlock(&g_mtx);
			break;
		case CHIAKI_EVENT_QUIT:
			pthread_mutex_lock(&g_mtx);
			g_quit = 1;
			g_quit_reason = ev->quit.reason;
			snprintf(g_quit_str, sizeof(g_quit_str), "%s", ev->quit.reason_str ? ev->quit.reason_str : "");
			pthread_cond_broadcast(&g_cond);
			pthread_mutex_unlock(&g_mtx);
			break;
		default:
			break;
	}
}

static const char *quit_hint(ChiakiQuitReason r)
{
	switch(r)
	{
		case CHIAKI_QUIT_REASON_SESSION_REQUEST_RP_IN_USE:
			return "PS5 baska bir Remote Play istemcisine bagli (or. PC'deki CouchSubs). Onu kapatip tekrar deneyin.";
		case CHIAKI_QUIT_REASON_SESSION_REQUEST_CONNECTION_REFUSED:
		case CHIAKI_QUIT_REASON_CTRL_CONNECTION_REFUSED:
			return "PS5 baglantiyi reddetti: kapali/bekleme modunda olabilir ('ps5grab wake') ya da kayit gecersiz ('ps5grab register').";
		case CHIAKI_QUIT_REASON_SESSION_REQUEST_UNKNOWN:
		case CHIAKI_QUIT_REASON_CTRL_CONNECT_FAILED:
			return "PS5'e ulasilamadi: IP dogru mu, konsol acik mi? Kayit gecersizse 'ps5grab register' tekrarlayin.";
		case CHIAKI_QUIT_REASON_SESSION_REQUEST_RP_VERSION_MISMATCH:
			return "Remote Play surumu uyusmuyor.";
		case CHIAKI_QUIT_REASON_STREAM_CONNECTION_REMOTE_DISCONNECTED:
		case CHIAKI_QUIT_REASON_STREAM_CONNECTION_REMOTE_SHUTDOWN:
			return "PS5 baglantiyi kesti (konsol kapandi/uykuya gecti ya da baska istemci baglandi).";
		default:
			return "";
	}
}

static int cmd_stream(int argc, char **argv)
{
	const char *host = NULL, *path = NULL;
	int res = 720, fps = 30;
	static struct option opts[] = {
		{ "host", required_argument, 0, 'h' },
		{ "regist", required_argument, 0, 'r' },
		{ "res", required_argument, 0, 'R' },
		{ "fps", required_argument, 0, 'f' },
		{ "help", no_argument, 0, 'H' },
		{ 0 }
	};
	int c;
	while((c = getopt_long(argc, argv, "", opts, NULL)) != -1)
	{
		if(c == 'h') host = optarg;
		else if(c == 'r') path = optarg;
		else if(c == 'R') res = atoi(optarg);
		else if(c == 'f') fps = atoi(optarg);
		else if(c == 'H') { usage(stdout); return 0; }
		else { usage(stderr); return 2; }
	}
	if((res != 720 && res != 1080) || (fps != 30 && fps != 60))
	{
		fprintf(stderr, "--res 720|1080, --fps 30|60 olmali.\n");
		return 2;
	}
	Regist r;
	int rc = need_regist(path, &r);
	if(rc)
		return rc;
	if(!host)
		host = r.host;

	fprintf(stderr, "CODEC h264\n");

	ChiakiConnectInfo ci;
	memset(&ci, 0, sizeof(ci));
	ci.ps5 = true;
	ci.host = host;
	memcpy(ci.regist_key, r.regist_key, sizeof(ci.regist_key));
	memcpy(ci.morning, r.rp_key, sizeof(ci.morning));
	chiaki_connect_video_profile_preset(&ci.video_profile,
		res == 1080 ? CHIAKI_VIDEO_RESOLUTION_PRESET_1080p : CHIAKI_VIDEO_RESOLUTION_PRESET_720p,
		fps == 60 ? CHIAKI_VIDEO_FPS_PRESET_60 : CHIAKI_VIDEO_FPS_PRESET_30);
	ci.video_profile.codec = CHIAKI_CODEC_H264; // sozlesmede ilk satir 'CODEC h264'
	ci.video_profile_auto_downgrade = true;
	ci.audio_video_disabled = CHIAKI_AUDIO_DISABLED; // ses paketleri takion katmaninda atilir
	ci.packet_loss_max = 0.05; // chiaki-ng gui varsayilani
	ci.enable_idr_on_fec_failure = true; // bozuk karede yeni anahtar kare iste (OCR icin temiz goruntu)

	ChiakiSession session;
	ChiakiErrorCode err = chiaki_session_init(&session, &ci, &g_log);
	if(err != CHIAKI_ERR_SUCCESS)
	{
		fprintf(stderr, "Oturum hazirlanamadi: %s (host: %s)\n", chiaki_error_string(err), host);
		return 1;
	}
	chiaki_session_set_video_sample_cb(&session, video_cb, NULL);
	chiaki_session_set_event_cb(&session, event_cb, NULL);

	struct sigaction sa = { 0 };
	sa.sa_handler = on_signal;
	sigaction(SIGINT, &sa, NULL);
	sigaction(SIGTERM, &sa, NULL);
	signal(SIGPIPE, SIG_IGN); // ffmpeg kapanirsa fwrite hata dondursun

	err = chiaki_session_start(&session);
	if(err != CHIAKI_ERR_SUCCESS)
	{
		fprintf(stderr, "Oturum baslatilamadi: %s\n", chiaki_error_string(err));
		chiaki_session_fini(&session);
		return 1;
	}
	fprintf(stderr, "Baglaniliyor: %s (%dp %dfps)\n", host, res, fps);

	pthread_mutex_lock(&g_mtx);
	while(!g_quit && !g_write_failed && !g_pin_requested && !g_signal)
	{
		struct timespec ts;
		clock_gettime(CLOCK_REALTIME, &ts);
		ts.tv_nsec += 200000000L; // sinyali yakalamak icin 200 ms'de bir bak
		if(ts.tv_nsec >= 1000000000L) { ts.tv_sec++; ts.tv_nsec -= 1000000000L; }
		pthread_cond_timedwait(&g_cond, &g_mtx, &ts);
	}
	pthread_mutex_unlock(&g_mtx);

	chiaki_session_stop(&session);
	chiaki_session_join(&session);
	chiaki_session_fini(&session);

	if(g_pin_requested)
	{
		fprintf(stderr, "HATA: PS5 Remote Play giris PIN'i istiyor; desteklenmiyor. PS5'te giris PIN'ini kapatin.\n");
		return 1;
	}
	if(g_write_failed)
	{
		fprintf(stderr, "HATA: stdout'a yazilamadi (okuyan surec kapandi).\n");
		return 1;
	}
	if(g_signal && !g_quit)
	{
		fprintf(stderr, "Durduruldu (%lu kare).\n", g_frames);
		return 0;
	}
	fprintf(stderr, "HATA: oturum bitti: %s%s%s. %s (%lu kare)\n", chiaki_quit_reason_string(g_quit_reason),
		g_quit_str[0] ? " - " : "", g_quit_str, quit_hint(g_quit_reason), g_frames);
	return 1;
}

int main(int argc, char **argv)
{
	int argi = 1;
	if(argi < argc && strcmp(argv[argi], "-v") == 0)
	{
		g_verbose = 1;
		argi++;
	}
	if(argi >= argc || strcmp(argv[argi], "--help") == 0 || strcmp(argv[argi], "-h") == 0 || strcmp(argv[argi], "help") == 0)
	{
		usage(argi >= argc ? stderr : stdout);
		return argi >= argc ? 2 : 0;
	}
	chiaki_log_init(&g_log, g_verbose ? (CHIAKI_LOG_ALL & ~CHIAKI_LOG_VERBOSE) : (CHIAKI_LOG_WARNING | CHIAKI_LOG_ERROR), log_cb, NULL);
	if(chiaki_lib_init() != CHIAKI_ERR_SUCCESS)
	{
		fprintf(stderr, "libchiaki baslatilamadi.\n");
		return 1;
	}

	const char *cmd = argv[argi];
	int sub_argc = argc - argi;
	char **sub_argv = argv + argi;
	if(strcmp(cmd, "discover") == 0) return cmd_discover(sub_argc, sub_argv);
	if(strcmp(cmd, "register") == 0) return cmd_register(sub_argc, sub_argv);
	if(strcmp(cmd, "wake") == 0) return cmd_wake(sub_argc, sub_argv);
	if(strcmp(cmd, "stream") == 0) return cmd_stream(sub_argc, sub_argv);
	fprintf(stderr, "Bilinmeyen komut: %s\n\n", cmd);
	usage(stderr);
	return 2;
}

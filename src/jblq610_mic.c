// SPDX-License-Identifier: MIT
// Plugin LADSPA: redução de ruído (RNNoise) seguida de noise gate.
// Mono, 48 kHz (a taxa do RNNoise). A ABI LADSPA 1.1 está declarada aqui para
// não depender do ladspa-sdk.
#include <math.h>
#include <rnnoise.h>
#include <stdlib.h>
#include <string.h>

typedef struct { int hints; float min, max; } Faixa;
typedef struct Descritor {
    unsigned long id;
    const char *label;
    int props;
    const char *nome, *autor, *copyright;
    unsigned long n_portas;
    const int *portas;
    const char *const *nomes;
    const Faixa *faixas;
    void *dados;
    void *(*instantiate)(const struct Descritor *, unsigned long);
    void (*connect_port)(void *, unsigned long, float *);
    void (*activate)(void *);
    void (*run)(void *, unsigned long);
    void (*run_adding)(void *, unsigned long);
    void (*set_run_adding_gain)(void *, float);
    void (*deactivate)(void *);
    void (*cleanup)(void *);
} Descritor;

enum { ENTRADA = 1, SAIDA = 2, CONTROLE = 4, AUDIO = 8 };
enum { LIM_INF = 1, LIM_SUP = 2, PADRAO_0 = 0x200, PADRAO_MIN = 0x40 };
enum { P_IN, P_OUT, P_REDUCAO, P_GATE, N_PORTAS };

#define Q 480          // quadro do RNNoise: 10 ms
#define FS 48000.0f
#define ATRASO_RN 960  // atraso interno do RNNoise 0.2 (janela + 1 quadro de antecipação)
#define GATE_OFF -80.0f

typedef struct {
    DenoiseState *rn;
    float *porta[N_PORTAS];
    float ent[Q], sai[Q], seco[ATRASO_RN];
    int pos;
    float mix;         // redução suavizada, 0..1
    float env, ganho;  // detector e ganho do gate
    int espera;
} Mic;

static void ativar(void *h) {
    Mic *m = h;
    rnnoise_init(m->rn, NULL);
    memset(m->ent, 0, sizeof m->ent);
    memset(m->sai, 0, sizeof m->sai);
    memset(m->seco, 0, sizeof m->seco);
    m->pos = 0;
    m->env = 0;
    m->ganho = 1;
    m->espera = 0;
    m->mix = m->porta[P_REDUCAO] ? *m->porta[P_REDUCAO] / 100 : 0;
}

static void *criar(const Descritor *d, unsigned long fs) {
    (void)d;
    if (fs != (unsigned long)FS) return NULL;
    Mic *m = calloc(1, sizeof *m);
    if (!m) return NULL;
    if (!(m->rn = rnnoise_create(NULL))) {
        free(m);
        return NULL;
    }
    ativar(m);
    return m;
}

static void conectar(void *h, unsigned long p, float *dados) {
    if (p < N_PORTAS) ((Mic *)h)->porta[p] = dados;
}

static float limitar(float v, float a, float b) {
    return isfinite(v) ? fminf(fmaxf(v, a), b) : a;
}

// Processa um quadro cheio de m->ent para m->sai.
static void quadro(Mic *m, float alvo, float limiar_db) {
    float x[Q], y[Q];
    for (int i = 0; i < Q; i++) x[i] = m->ent[i] * 32768.0f;
    rnnoise_process_frame(m->rn, y, x);

    const float abre = powf(10, limiar_db / 20), fecha = abre * 0.5f;
    const float queda = expf(-1 / (0.020f * FS));
    const float ataque = 1 - expf(-1 / (0.002f * FS)), solta = 1 - expf(-1 / (0.060f * FS));
    for (int i = 0; i < Q; i++) {
        m->mix += (alvo - m->mix) * 0.0005f;
        // O sinal seco é atrasado para se alinhar ao do RNNoise.
        float v = m->seco[i] + (y[i] / 32768.0f - m->seco[i]) * m->mix;

        m->env = fmaxf(fabsf(v), m->env * queda);
        if (limiar_db <= GATE_OFF || m->env >= abre || (m->ganho > 0.5f && m->env >= fecha))
            m->espera = (int)(0.150f * FS);
        else if (m->espera > 0)
            m->espera--;
        float g = m->espera > 0 ? 1 : 0;
        m->ganho += (g - m->ganho) * (g > m->ganho ? ataque : solta);
        m->sai[i] = v * m->ganho;
    }
    memmove(m->seco, m->seco + Q, (ATRASO_RN - Q) * sizeof(float));
    memcpy(m->seco + ATRASO_RN - Q, m->ent, sizeof m->ent);
}

static void rodar(void *h, unsigned long n) {
    Mic *m = h;
    const float *in = m->porta[P_IN];
    float *out = m->porta[P_OUT];
    float alvo = limitar(*m->porta[P_REDUCAO], 0, 100) / 100;
    float limiar = limitar(*m->porta[P_GATE], GATE_OFF, 0);
    for (unsigned long i = 0; i < n; i++) {
        float e = limitar(in[i], -8, 8);  // in e out podem ser o mesmo buffer
        out[i] = m->sai[m->pos];
        m->ent[m->pos] = e;
        if (++m->pos == Q) {
            m->pos = 0;
            quadro(m, alvo, limiar);
        }
    }
}

static void destruir(void *h) {
    rnnoise_destroy(((Mic *)h)->rn);
    free(h);
}

static const int portas[] = {ENTRADA | AUDIO, SAIDA | AUDIO, ENTRADA | CONTROLE, ENTRADA | CONTROLE};
static const char *const nomes[] = {"In", "Out", "Reducao", "Gate"};
static const Faixa faixas[] = {
    {0, 0, 0}, {0, 0, 0},
    {LIM_INF | LIM_SUP | PADRAO_0, 0, 100},
    {LIM_INF | LIM_SUP | PADRAO_MIN, GATE_OFF, 0},
};
static const Descritor desc = {
    .id = 0x4A610, .label = "jblq610_mic", .nome = "jblq610: ruido e gate",
    .autor = "Thiago Vespa", .copyright = "MIT", .n_portas = N_PORTAS,
    .portas = portas, .nomes = nomes, .faixas = faixas,
    .instantiate = criar, .connect_port = conectar, .activate = ativar,
    .run = rodar, .cleanup = destruir,
};

__attribute__((visibility("default"))) const Descritor *ladspa_descriptor(unsigned long i) {
    return i ? NULL : &desc;
}

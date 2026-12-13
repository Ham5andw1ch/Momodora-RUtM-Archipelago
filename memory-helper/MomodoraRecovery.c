// Steam 1.07 inventory and active-item hooks. All GameMaker calls run on its game thread.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <string.h>

enum {
    RETURN_CHARM = 33,
    CAT_SPHERE = 24,
    START_ROOM = 21,
    START_X = 64,
    START_Y = 192,
    REAL = 0,
    STRING = 1,
    ARRAY = 2,
};

typedef struct {
    union {
        double real;
        void *pointer;
    };
    uint32_t flags;
    uint32_t kind;
} Value;

typedef Value *(__cdecl *Script)(void *, void *, Value *, int, Value **);

static BYTE *image;

#define ENGINE(type, rva) ((type)(image + (rva)))
#define SCRIPT(rva) ENGINE(Script, rva)

static BYTE *player_values(void)
{
    BYTE *player = *ENGINE(BYTE **, 0x2371ea8);
    return player ? *(BYTE **)(player + 4) : NULL;
}

static BYTE *global_values(void)
{
    BYTE **globals = *ENGINE(BYTE ***, 0x2379600);
    return globals && *globals ? *(BYTE **)(*globals + 4) : NULL;
}

static BYTE *save_values(BYTE *globals)
{
    BYTE *save = *(BYTE **)(globals + 0x60);
    BYTE *record = save ? *(BYTE **)(save + 4) : NULL;
    return record ? *(BYTE **)(record + 4) : NULL;
}

static Value real(double number)
{
    return (Value){ .real = number };
}

static BOOL is_real(const Value *value, double number)
{
    return value->kind == REAL && value->real == number;
}

static BOOL selected_return_charm(void)
{
    BYTE *player = player_values();
    if (!player)
        return FALSE;
    Value *equipment = (Value *)(player + 0x560);
    Value *selected = (Value *)(player + 0xbe0);
    if (equipment->kind != ARRAY || !equipment->pointer || selected->kind != REAL ||
        !(selected->real >= 0 && selected->real < 3))
        return FALSE;
    BYTE *dimension = *(BYTE **)((BYTE *)equipment->pointer + 4);
    Value *slots = dimension ? *(Value **)(dimension + 4) : NULL;
    return slots && *(int *)dimension == 5 &&
        is_real(&slots[(int)selected->real], RETURN_CHARM);
}

static BOOL can_return(BYTE *globals)
{
    BYTE *player = player_values();
    return globals && player && save_values(globals) &&
        is_real((Value *)(globals + 0x790), 1) &&
        is_real((Value *)(globals + 0x670), 0) &&
        is_real((Value *)(globals + 0xad0), 0) &&
        ((Value *)player)->real > 0;
}

static void replace_text(Value *cell, const char *text)
{
    if (cell->kind == STRING && cell->pointer &&
        strcmp(*(const char **)cell->pointer, text) == 0)
        return;
    ENGINE(void (__cdecl *)(Value *), 0x1600)(cell);
    *cell = real(0);
    ENGINE(void (__cdecl *)(Value *, const char *), 0x5c4870)(cell, text);
}

static Value *inventory_step(void *self, void *other, Value *result, int argc, Value **argv)
{
    // StepInventoryMenu runs after the item grid and the save's lists are initialized.
    BYTE *globals = global_values();
    if (!globals || !is_real((Value *)(globals + 0x790), 1))
        return SCRIPT(0x171120)(self, other, result, argc, argv);

    BYTE *grids = *ENGINE(BYTE **, 0x23782f4);
    Value **rows = grids ? *(Value ***)(grids + 0x14) : NULL;
    if (rows && *rows) {
        Value *charm = *rows + RETURN_CHARM * 6;
        Value *sphere = *rows + CAT_SPHERE * 6;
        replace_text(&charm[1], "Return Charm");
        replace_text(&charm[2], "Use to return to the beginning of Lun.");
        replace_text(&charm[5], "");
        charm[3] = sphere[3];
        charm[4] = real(-1);

        Value id = real(RETURN_CHARM);
        Value uses = real(-1);
        Value found = real(0);
        Value *args[] = { &id, &uses };
        SCRIPT(0x7c9c0)(self, other, &found, 1, args); // inventoryHasItem also checks equipment.
        if (is_real(&found, 0))
            SCRIPT(0x73bd0)(self, other, &found, 2, args); // inventoryAdd appends both lists.
    }
    return SCRIPT(0x171120)(self, other, result, argc, argv);
}

static Value *equip_can_use(void *self, void *other, Value *result, int argc, Value **argv)
{
    if (!selected_return_charm())
        return SCRIPT(0x76260)(self, other, result, argc, argv);
    *result = real(can_return(global_values()) ? 1 : 0);
    return result;
}

static Value *equip_use(void *self, void *other, Value *result, int argc, Value **argv)
{
    if (!selected_return_charm())
        return SCRIPT(0x76640)(self, other, result, argc, argv);

    BYTE *globals = global_values();
    if (can_return(globals)) {
        // Return to the western trail in the first playable room. The native
        // warp handles room loading and positioning with the current save.
        Value room = real(START_ROOM);
        Value x = real(START_X);
        Value y = real(START_Y);
        Value reply = real(0);
        Value *destination[] = { &room, &x, &y };
        *(Value *)(save_values(globals) + 0x760) = real(0); // Human form on arrival.
        SCRIPT(0x1a2420)(self, other, &reply, 3, destination);
    }
    return result;
}

void InstallRecoveryItem(BYTE *module)
{
    // Replace only the three verified CALL instructions in Steam 1.07. Check
    // every site before changing any, and acquire write access for the whole set.
    struct {
        DWORD rva;
        BYTE expected[5];
        Script replacement;
        DWORD protection;
    } hooks[] = {
        { 0x49c0ae, { 0xe8, 0x6d, 0x50, 0xcd, 0xff }, inventory_step, 0 },
        { 0x1aca16, { 0xe8, 0x45, 0x98, 0xec, 0xff }, equip_can_use, 0 },
        { 0x1acbfc, { 0xe8, 0x3f, 0x9a, 0xec, 0xff }, equip_use, 0 },
    };
    for (unsigned i = 0; i < ARRAYSIZE(hooks); ++i)
        if (memcmp(module + hooks[i].rva, hooks[i].expected, sizeof hooks[i].expected))
            return;

    unsigned writable = 0;
    while (writable < ARRAYSIZE(hooks) &&
        VirtualProtect(module + hooks[writable].rva, 5, PAGE_EXECUTE_READWRITE, &hooks[writable].protection))
        ++writable;

    if (writable == ARRAYSIZE(hooks)) {
        image = module;
        for (unsigned i = 0; i < ARRAYSIZE(hooks); ++i) {
            BYTE *call = module + hooks[i].rva;
            uint32_t displacement = (uintptr_t)hooks[i].replacement - (uintptr_t)(call + 5);
            memcpy(call + 1, &displacement, sizeof displacement);
            FlushInstructionCache(GetCurrentProcess(), call, 5);
        }
    }
    while (writable) {
        --writable;
        DWORD ignored;
        VirtualProtect(module + hooks[writable].rva, 5, hooks[writable].protection, &ignored);
    }
}

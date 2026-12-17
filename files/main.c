/*
 * 声光控延时开关课程设计主程序（SDCC 编译器语法）
 * 主控：AT89C52（Proteus仿真）/ STC89C52（实物）
 * 晶振：11.0592MHz，供电：+5V
 * 外设：ADC0832(U3)、LM358声音比较器、PC817+5V继电器、状态LED、3个独立按键、LCD1602(LM016L)
 */

#include <8052.h>

/* ==================== 引脚定义（严格按冻结表） ==================== */
/* ADC0832（标号 U3） */
__sbit __at (0x90) ADC_CS;    /* P1.0：片选，低电平有效 */
__sbit __at (0x91) ADC_CLK;   /* P1.1：串行时钟 */
__sbit __at (0x92) ADC_DI;    /* P1.2：串行数据输入 */
__sbit __at (0x93) ADC_DO;    /* P1.3：串行数据输出 */

/* 继电器与状态指示灯 */
__sbit __at (0x94) RELAY;     /* P1.4：继电器控制，0=吸合开灯，1=断开灭灯 */
__sbit __at (0x95) LED_ST;    /* P1.5：状态指示灯，0=亮（设置模式），1=灭 */

/* 声音比较器输入与独立按键 */
__sbit __at (0xB2) SOUND_IN;  /* P3.2：LM358比较器输出，1=有声，0=无声 */
__sbit __at (0xB4) KEY_SET;   /* P3.4：设置模式切换键，低电平有效 */
__sbit __at (0xB5) KEY_ADD;   /* P3.5：参数加键，低电平有效 */
__sbit __at (0xB6) KEY_SUB;   /* P3.6：参数减键，低电平有效 */

/* LCD1602（LM016L），8位数据总线直接接 P0 口 */
__sbit __at (0xA0) LCD_RS;    /* P2.0：寄存器选择，0=指令，1=数据 */
__sbit __at (0xA1) LCD_RW;    /* P2.1：读写控制，0=写，1=读 */
__sbit __at (0xA2) LCD_E;     /* P2.2：使能信号，高脉冲有效 */

/* ==================== 全局状态与参数变量 ==================== */
unsigned char light_val = 0;          /* 当前光照ADC滤波值（0~255，值越大越亮） */
unsigned char light_th  = 120;        /* 光照阈值，默认120，范围10~250，步进5 */
unsigned char delay_set = 30;         /* 设定延时时间（秒），默认30，范围30~60，步进5 */
unsigned char delay_cnt = 0;          /* 当前剩余倒计时（秒） */
unsigned char set_mode  = 0;          /* 工作模式：0=正常，1=调光阈值，2=调延时 */
unsigned char lamp_on   = 0;          /* 灯当前状态：0=灭，1=亮 */

volatile unsigned char t0_cnt   = 0;  /* 定时器0的50ms中断计数器（0~19） */
volatile unsigned char sec_flag = 0;  /* 1秒定时到达标志 */

/* ==================== 函数声明 ==================== */
void Delay10Us(unsigned char n);
void DelayMs(unsigned int ms);
void Timer0_Init(void);
void Timer0_ISR(void) __interrupt(1);
unsigned char ADC0832_ReadCH0(void);
unsigned char ADC0832_ReadAvg(void);
void LCD_WriteCmd(unsigned char cmd);
void LCD_WriteData(unsigned char dat);
void LCD_SetCursor(unsigned char row, unsigned char col);
void LCD_WriteStr(const char *str);
void LCD_WriteNum2(unsigned char num);
void LCD_WriteNum3(unsigned char num);
void LCD_Init(void);
void LCD_Update(void);
void Key_Scan(void);
void Control_Logic(void);

/* ==================== 延时函数（空循环） ==================== */
/*
 * 约 10*n 微秒延时（11.0592MHz，1机器周期≈1.085us）
 * 使用 volatile 防止 SDCC 编译器优化掉空循环，单次迭代约 9~11us
 */
void Delay10Us(unsigned char n)
{
    volatile unsigned char i;
    for (i = 0; i < n; i++)
    {
    }
}

/*
 * 约 ms 毫秒延时（11.0592MHz，1机器周期≈1.085us）
 * 内层 volatile 空循环 105 次约 1ms（具体受 SDCC 生成代码影响略有偏差）
 */
void DelayMs(unsigned int ms)
{
    unsigned int i;
    volatile unsigned char j;
    for (i = 0; i < ms; i++)
    {
        for (j = 0; j < 105; j++)
        {
        }
    }
}

/* ==================== 定时器0配置与中断 ==================== */
/*
 * 定时器0初始化：工作方式1（16位定时），11.0592MHz 下定时 50ms
 * 计数值 = 50ms / 1.085069us = 46080，初值 = 65536 - 46080 = 19456 = 0x4C00
 */
void Timer0_Init(void)
{
    TMOD = (TMOD & 0xF0) | 0x01; /* 仅设置T0为方式1，不影响T1 */
    TH0 = 0x4C;
    TL0 = 0x00;
    t0_cnt = 0;
    sec_flag = 0;
    ET0 = 1; /* 允许定时器0中断 */
    TR0 = 1; /* 启动定时器0 */
    EA = 1;  /* 开启总中断 */
}

/*
 * 定时器0中断服务程序：每 50ms 触发一次，满 20 次（1秒）置位 sec_flag
 */
void Timer0_ISR(void) __interrupt(1)
{
    TH0 = 0x4C;
    TL0 = 0x00;
    t0_cnt++;
    if (t0_cnt >= 20)
    {
        t0_cnt = 0;
        sec_flag = 1;
    }
}

/* ==================== ADC0832 驱动（CH0 单端采集） ==================== */
/*
 * 读取 ADC0832 通道 CH0 单次转换值（8位，MSB先行）
 * 标准时序：起始位=1，SGL=1（单端），ODD=0（CH0），随后8个时钟下降沿移出B7~B0
 */
unsigned char ADC0832_ReadCH0(void)
{
    unsigned char i;
    unsigned char dat = 0;

    ADC_CS = 1;
    ADC_CLK = 0;
    ADC_DI = 1;
    ADC_DO = 1; /* 51准双向口作为输入前先写1 */
    Delay10Us(1);

    ADC_CS = 0; /* 片选拉低，启动转换 */
    Delay10Us(1);

    /* 第1个时钟上升沿：锁存起始位 1 */
    ADC_DI = 1;
    Delay10Us(1);
    ADC_CLK = 1;
    Delay10Us(1);
    ADC_CLK = 0;
    Delay10Us(1);

    /* 第2个时钟上升沿：锁存 SGL=1（单端模式） */
    ADC_DI = 1;
    Delay10Us(1);
    ADC_CLK = 1;
    Delay10Us(1);
    ADC_CLK = 0;
    Delay10Us(1);

    /* 第3个时钟上升沿：锁存 ODD=0（选择CH0），下降沿后DO退出高阻 */
    ADC_DI = 0;
    Delay10Us(1);
    ADC_CLK = 1;
    Delay10Us(1);
    ADC_CLK = 0;
    Delay10Us(1);

    /* 释放DI，连续8个时钟下降沿读取MSB先行的8位数据 */
    ADC_DI = 1;
    ADC_DO = 1;
    for (i = 0; i < 8; i++)
    {
        ADC_CLK = 1;
        Delay10Us(1);
        ADC_CLK = 0;
        Delay10Us(1);

        dat <<= 1;
        if (ADC_DO)
        {
            dat |= 0x01;
        }
    }

    ADC_CS = 1; /* 片选拉高，结束本次转换 */
    ADC_CLK = 0;
    return dat;
}

/*
 * 中位值平均滤波：连续采集5次，去掉1个最大值和1个最小值，剩余3次求平均
 * 求和变量使用 unsigned int（最大 5*255=1275），避免溢出
 */
unsigned char ADC0832_ReadAvg(void)
{
    unsigned char i;
    unsigned char val;
    unsigned char max_val = 0;
    unsigned char min_val = 255;
    unsigned int sum = 0;

    for (i = 0; i < 5; i++)
    {
        val = ADC0832_ReadCH0();
        sum += val;
        if (val > max_val)
        {
            max_val = val;
        }
        if (val < min_val)
        {
            min_val = val;
        }
        Delay10Us(5);
    }

    sum = sum - max_val - min_val;
    return (unsigned char)(sum / 3);
}

/* ==================== LCD1602 驱动 ==================== */
/* 写命令到 LCD1602 */
void LCD_WriteCmd(unsigned char cmd)
{
    LCD_RS = 0;
    LCD_RW = 0;
    LCD_E = 0;
    P0 = cmd;
    Delay10Us(1);
    LCD_E = 1;
    Delay10Us(2);
    LCD_E = 0;

    if ((cmd == 0x01) || (cmd == 0x02))
    {
        DelayMs(5); /* 清屏/光标归位耗时较长 */
    }
    else
    {
        Delay10Us(10); /* 普通命令执行时间约 40us，留足余量 */
    }
}

/* 写1字节字符数据到 LCD1602 */
void LCD_WriteData(unsigned char dat)
{
    LCD_RS = 1;
    LCD_RW = 0;
    LCD_E = 0;
    P0 = dat;
    Delay10Us(1);
    LCD_E = 1;
    Delay10Us(2);
    LCD_E = 0;
    Delay10Us(10);
}

/* 设置光标位置：row=0为第1行，row=1为第2行，col=0~15 */
void LCD_SetCursor(unsigned char row, unsigned char col)
{
    if (row == 0)
    {
        LCD_WriteCmd((unsigned char)(0x80 + col));
    }
    else
    {
        LCD_WriteCmd((unsigned char)(0xC0 + col));
    }
}

/* 写入以 '\0' 结尾的字符串 */
void LCD_WriteStr(const char *str)
{
    while (*str != '\0')
    {
        LCD_WriteData((unsigned char)(*str));
        str++;
    }
}

/* 固定2位十进制补零显示（00~99） */
void LCD_WriteNum2(unsigned char num)
{
    LCD_WriteData((unsigned char)(((num / 10) % 10) + '0'));
    LCD_WriteData((unsigned char)((num % 10) + '0'));
}

/* 固定3位十进制补零显示（000~255） */
void LCD_WriteNum3(unsigned char num)
{
    LCD_WriteData((unsigned char)((num / 100) + '0'));
    LCD_WriteData((unsigned char)(((num / 10) % 10) + '0'));
    LCD_WriteData((unsigned char)((num % 10) + '0'));
}

/* LCD1602 初始化（0x38 / 0x0C / 0x06 / 0x01，带足够延时） */
void LCD_Init(void)
{
    DelayMs(20);        /* 上电稳定延时 */
    LCD_WriteCmd(0x38); /* 8位数据总线、2行显示、5x7点阵 */
    DelayMs(5);
    LCD_WriteCmd(0x0C); /* 显示开、无光标、不闪烁 */
    DelayMs(2);
    LCD_WriteCmd(0x06); /* 写入字符后地址自动加1、画面不滚屏 */
    DelayMs(2);
    LCD_WriteCmd(0x01); /* 清屏 */
    DelayMs(5);
}

/*
 * 刷新 LCD1602 两行内容（每行写满16字符，避免残留且无清屏闪烁）
 * 第1行："L:xxx TH:xxx S:x"
 * 第2行：
 *   模式0（正常）：  "T:xxs LAMP:ON   " 或 "T:xxs LAMP:OFF  "
 *   模式1（调阈值）："SET LIGHT TH    "
 *   模式2（调延时）："SET TIME: xx s  "
 */
void LCD_Update(void)
{
    unsigned char show_sec;

    /* 第1行（共16列） */
    LCD_SetCursor(0, 0);
    LCD_WriteStr("L:");
    LCD_WriteNum3(light_val);
    LCD_WriteStr(" TH:");
    LCD_WriteNum3(light_th);
    LCD_WriteStr(" S:");
    LCD_WriteData(SOUND_IN ? '1' : '0');

    /* 第2行（共16列） */
    LCD_SetCursor(1, 0);
    if (set_mode == 0)
    {
        show_sec = lamp_on ? delay_cnt : delay_set;
        LCD_WriteStr("T:");
        LCD_WriteNum2(show_sec);
        LCD_WriteStr("s LAMP:");
        if (lamp_on)
        {
            LCD_WriteStr("ON   ");
        }
        else
        {
            LCD_WriteStr("OFF  ");
        }
    }
    else if (set_mode == 1)
    {
        LCD_WriteStr("SET LIGHT TH    ");
    }
    else
    {
        LCD_WriteStr("SET TIME: ");
        LCD_WriteNum2(delay_set);
        LCD_WriteStr(" s  ");
    }
}

/* ==================== 按键扫描与参数调节 ==================== */
/*
 * 独立按键扫描：20ms消抖 + 等待松手
 * KEY_SET：循环切换 set_mode（0正常 -> 1调光阈值 -> 2调延时）
 * KEY_ADD / KEY_SUB：在设置模式下按步进5加减参数
 */
void Key_Scan(void)
{
    /* 设置模式切换键 */
    if (KEY_SET == 0)
    {
        DelayMs(20);
        if (KEY_SET == 0)
        {
            set_mode++;
            if (set_mode > 2)
            {
                set_mode = 0;
            }
            /* 状态灯 LED_ST 低电平亮：设置模式亮，正常模式灭 */
            LED_ST = (set_mode == 0) ? 1 : 0;

            while (KEY_SET == 0)
            {
            }
            DelayMs(10);
        }
    }

    /* 参数加键 */
    if (KEY_ADD == 0)
    {
        DelayMs(20);
        if (KEY_ADD == 0)
        {
            if (set_mode == 1)
            {
                if (light_th <= 245)
                {
                    light_th += 5;
                }
                else
                {
                    light_th = 250;
                }
            }
            else if (set_mode == 2)
            {
                if (delay_set <= 55)
                {
                    delay_set += 5;
                }
                else
                {
                    delay_set = 60;
                }
            }

            while (KEY_ADD == 0)
            {
            }
            DelayMs(10);
        }
    }

    /* 参数减键 */
    if (KEY_SUB == 0)
    {
        DelayMs(20);
        if (KEY_SUB == 0)
        {
            if (set_mode == 1)
            {
                if (light_th >= 15)
                {
                    light_th -= 5;
                }
                else
                {
                    light_th = 10;
                }
            }
            else if (set_mode == 2)
            {
                if (delay_set >= 35)
                {
                    delay_set -= 5;
                }
                else
                {
                    delay_set = 30;
                }
            }

            while (KEY_SUB == 0)
            {
            }
            DelayMs(10);
        }
    }
}

/* ==================== 声光控延时核心逻辑 ==================== */
void Control_Logic(void)
{
    /* 环境较亮（light_val >= light_th）：强制灭灯并清倒计时 */
    if (light_val >= light_th)
    {
        lamp_on = 0;
        RELAY = 1;
        delay_cnt = 0;
        sec_flag = 0;
        return;
    }

    /* 环境较暗且未开灯且检测到声音高电平：延时15ms复检仍为高才开灯 */
    if ((lamp_on == 0) && (SOUND_IN == 1))
    {
        DelayMs(15);
        if (SOUND_IN == 1)
        {
            lamp_on = 1;
            RELAY = 0; /* 低电平吸合继电器开灯 */
            delay_cnt = delay_set;
            /* 原子清零50ms计数与秒标志，保证首秒计时完整 */
            ET0 = 0;
            t0_cnt = 0;
            sec_flag = 0;
            ET0 = 1;
            return;
        }
    }

    /* 开灯期间不重触发，仅响应1秒标志递减倒计时，归零后自动灭灯 */
    if (sec_flag)
    {
        sec_flag = 0;
        if (lamp_on)
        {
            if (delay_cnt > 0)
            {
                delay_cnt--;
            }
            if (delay_cnt == 0)
            {
                lamp_on = 0;
                RELAY = 1; /* 断开继电器灭灯 */
            }
        }
    }
}

/* ==================== 主函数 ==================== */
void main(void)
{
    /* 上电默认输出安全状态：继电器断开灭灯、状态灯灭 */
    RELAY = 1;
    LED_ST = 1;

    /* 51准双向输入引脚置1，SPI空闲电平初始化 */
    SOUND_IN = 1;
    KEY_SET = 1;
    KEY_ADD = 1;
    KEY_SUB = 1;
    ADC_CS = 1;
    ADC_CLK = 0;
    ADC_DI = 1;
    ADC_DO = 1;

    /* 外设初始化 */
    LCD_Init();
    Timer0_Init();

    /* 主循环：采光 -> 扫键 -> 声光控逻辑 -> 刷屏 -> 延时约50ms */
    while (1)
    {
        light_val = ADC0832_ReadAvg();
        Key_Scan();
        Control_Logic();
        LCD_Update();
        DelayMs(50);
    }
}

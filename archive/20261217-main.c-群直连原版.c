#include <reg52.h>

// ================= 1. 引脚定义（100%对应你的Proteus图） =================
// ADC0832 光照采集引脚
sbit ADC_CS   = P1^0;
sbit ADC_CLK  = P1^1;
sbit ADC_DI   = P1^2;
sbit ADC_DO   = P1^3;

// 执行与指示输出（均为低电平有效）
sbit RELAY    = P1^4;   // 接PC817第2脚：0=继电器吸合开灯，1=断开灭灯
sbit LED_ST   = P1^5;   // 接D3红灯负极：0=亮（设置模式提示），1=灭

// 声音检测与按键输入
sbit SOUND_IN = P3^2;   // 接LM358第7脚：1=检测到声音，0=无声
sbit KEY_SET  = P3^4;   // 按键1：切换模式（正常 / 调光阈值 / 调延时）
sbit KEY_ADD  = P3^5;   // 按键2：数值加
sbit KEY_SUB  = P3^6;   // 按键3：数值减

// LCD1602 液晶控制引脚（数据口 D0~D7 接 P0）
sbit LCD_RS   = P2^0;
sbit LCD_RW   = P2^1;
sbit LCD_E    = P2^2;
#define LCD_DATA P0

// ================= 2. 全局变量定义 =================
unsigned char light_val   = 0;    // 当前光照值 (0~255，越小越暗)
unsigned char light_th    = 120;  // 光照阈值（低于此值判定为夜晚，可按键调）
unsigned char delay_set   = 30;   // 设定延时时间（任务书要求 30~60秒）
unsigned char delay_cnt   = 0;    // 当前剩余倒计时（秒）
unsigned char set_mode    = 0;    // 0=正常监控, 1=调光阈值, 2=调延时时间
unsigned char tick_50ms   = 0;    // 定时器 50ms 计数（20次=1秒）
bit lamp_on               = 0;    // 灯光标志：1=开灯中，0=已灭灯
bit sec_flag              = 0;    // 1秒到达标志

// ================= 3. 简单延时子程序 =================
void Delay_ms(unsigned int ms) {
    unsigned int i, j;
    for (i = 0; i < ms; i++)
        for (j = 0; j < 110; j++);
}

// ================= 4. LCD1602 显示驱动子程序 =================
void LCD_WriteCmd(unsigned char cmd) {
    LCD_RS = 0; LCD_RW = 0;
    LCD_DATA = cmd;
    LCD_E = 1; Delay_ms(1); LCD_E = 0;
}

void LCD_WriteData(unsigned char dat) {
    LCD_RS = 1; LCD_RW = 0;
    LCD_DATA = dat;
    LCD_E = 1; Delay_ms(1); LCD_E = 0;
}

void LCD_Init(void) {
    Delay_ms(15);
    LCD_WriteCmd(0x38);  // 8位数据接口，2行显示
    LCD_WriteCmd(0x0C);  // 开显示，不显示光标
    LCD_WriteCmd(0x06);  // 写入后光标右移
    LCD_WriteCmd(0x01);  // 清屏
    Delay_ms(2);
}

void LCD_ShowStr(unsigned char row, unsigned char col, char *str) {
    unsigned char addr = (row == 0) ? (0x80 + col) : (0xC0 + col);
    LCD_WriteCmd(addr);
    while (*str != '\0') {
        LCD_WriteData(*str++);
    }
}

void LCD_ShowNum3(unsigned char row, unsigned char col, unsigned char num) {
    unsigned char addr = (row == 0) ? (0x80 + col) : (0xC0 + col);
    LCD_WriteCmd(addr);
    LCD_WriteData(num / 100 + '0');
    LCD_WriteData((num % 100) / 10 + '0');
    LCD_WriteData(num % 10 + '0');
}

void LCD_ShowNum2(unsigned char row, unsigned char col, unsigned char num) {
    unsigned char addr = (row == 0) ? (0x80 + col) : (0xC0 + col);
    LCD_WriteCmd(addr);
    LCD_WriteData(num / 10 + '0');
    LCD_WriteData(num % 10 + '0');
}

// ================= 5. ADC0832 光照采集与均值滤波子程序 =================
unsigned char ADC0832_ReadCH0(void) {
    unsigned char i, dat = 0;
    ADC_CS = 0;
    // 发送起始位(1) + 单端模式(1) + 通道CH0(0)
    ADC_CLK = 0; ADC_DI = 1; ADC_CLK = 1; ADC_CLK = 0;
    ADC_DI  = 1; ADC_CLK = 1; ADC_CLK = 0;
    ADC_DI  = 0; ADC_CLK = 1; ADC_CLK = 0;
    ADC_DI  = 1;  // 释放数据线

    // 读取 8 位数字量（高位在前）
    for (i = 0; i < 8; i++) {
        ADC_CLK = 1;
        dat <<= 1;
        if (ADC_DO) dat |= 0x01;
        ADC_CLK = 0;
    }
    ADC_CS = 1;
    return dat;
}

unsigned char Get_Light_Filter(void) {
    unsigned int sum = 0;
    unsigned char i;
    for (i = 0; i < 5; i++) {
        sum += ADC0832_ReadCH0();
    }
    return (unsigned char)(sum / 5);  // 5次平均滤波，抗干扰
}

// ================= 6. 定时器0初始化（11.0592MHz 精准50ms） =================
void Timer0_Init(void) {
    TMOD &= 0xF0;
    TMOD |= 0x01;   // 定时器0，模式1（16位定时）
    TH0 = 0x4C;     // 50ms 初值 (11.0592MHz)
    TL0 = 0x00;
    ET0 = 1;        // 开定时器0中断
    EA  = 1;        // 开总中断
    TR0 = 1;        // 启动定时器
}

void Timer0_ISR(void) interrupt 1 {
    TH0 = 0x4C;
    TL0 = 0x00;
    tick_50ms++;
    if (tick_50ms >= 20) {  // 20 * 50ms = 1秒
        tick_50ms = 0;
        sec_flag = 1;
    }
}

// ================= 7. 按键扫描子程序（调阈值 / 调30~60s延时） =================
void Key_Scan(void) {
    if (KEY_SET == 0) {
        Delay_ms(20);
        if (KEY_SET == 0) {
            set_mode++;
            if (set_mode > 2) set_mode = 0;
            while (KEY_SET == 0);  // 等松手
        }
    }
    if (KEY_ADD == 0) {
        Delay_ms(20);
        if (KEY_ADD == 0) {
            if (set_mode == 1 && light_th <= 245) light_th += 5;
            if (set_mode == 2 && delay_set < 60)  delay_set += 5;
            while (KEY_ADD == 0);
        }
    }
    if (KEY_SUB == 0) {
        Delay_ms(20);
        if (KEY_SUB == 0) {
            if (set_mode == 1 && light_th >= 15)  light_th -= 5;
            if (set_mode == 2 && delay_set > 30)  delay_set -= 5;
            while (KEY_SUB == 0);
        }
    }
}

// ================= 8. 声光控逻辑与输出控制子程序 =================
void Control_Logic(void) {
    // 1) 状态灯：进入设置模式时点亮，正常模式熄灭
    LED_ST = (set_mode != 0) ? 0 : 1;

    // 2) 白天强光：强制保持关灯（即使有声音也不开）
    if (light_val >= light_th) {
        lamp_on = 0;
        delay_cnt = 0;
        RELAY = 1;
        return;
    }

    // 3) 夜晚暗光：未开灯时检测有效声音触发（软件消抖防杂音）
    //    开灯倒计时期间不重复重置，防止连续噪声一直不灭灯
    if (!lamp_on && SOUND_IN == 1) {
        Delay_ms(15);  // 15ms 软件滤波确认不是毛刺干扰
        if (SOUND_IN == 1) {
            lamp_on = 1;
            delay_cnt = delay_set;
            RELAY = 0;  // 继电器吸合开灯
        }
    }

    // 4) 1秒倒计时处理
    if (sec_flag) {
        sec_flag = 0;
        if (lamp_on) {
            if (delay_cnt > 0) delay_cnt--;
            if (delay_cnt == 0) {
                lamp_on = 0;
                RELAY = 1;  // 延时结束，自动关灯
            }
        }
    }
}

// ================= 9. LCD1602 刷新显示子程序 =================
void Display_Update(void) {
    // 第1行：L:当前光照  TH:光阈值  S:声音状态
    LCD_ShowStr(0, 0, "L:");
    LCD_ShowNum3(0, 2, light_val);
    LCD_ShowStr(0, 5, " TH:");
    LCD_ShowNum3(0, 9, light_th);
    LCD_ShowStr(0, 12, " S:");
    LCD_WriteData(SOUND_IN ? '1' : '0');

    // 第2行：根据模式显示倒计时或设置提示
    if (set_mode == 0) {
        LCD_ShowStr(1, 0, "T:");
        LCD_ShowNum2(1, 2, lamp_on ? delay_cnt : delay_set);
        LCD_ShowStr(1, 4, "s  LAMP:");
        LCD_ShowStr(1, 12, lamp_on ? "ON  " : "OFF ");
    } else if (set_mode == 1) {
        LCD_ShowStr(1, 0, "SET LIGHT TH    ");
    } else {
        LCD_ShowStr(1, 0, "SET TIME: ");
        LCD_ShowNum2(1, 10, delay_set);
        LCD_ShowStr(1, 12, "s   ");
    }
}

// ================= 10. 主函数 =================
void main(void) {
    RELAY  = 1;   // 上电默认关灯
    LED_ST = 1;   // 上电默认灭状态灯
    LCD_Init();
    Timer0_Init();

    while (1) {
        light_val = Get_Light_Filter();  // 1. 采集光照（滤波）
        Key_Scan();                      // 2. 扫描按键
        Control_Logic();                 // 3. 声光控判断与输出
        Display_Update();                // 4. 刷新屏幕
        Delay_ms(50);
    }
}

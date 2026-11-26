/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx,ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        // 不引远程字体（桌面 CSP 只允许 'self'）：西文用系统衬线，中文落到
        // 系统自带的宋/明体，各自有就渲染，没有就继续往下退。
        serif: [
          'Georgia', '"Times New Roman"', '"Songti SC"', '"Source Han Serif SC"',
          '"Noto Serif CJK SC"', 'SimSun', 'serif',
        ],
      },
      colors: {
        lunar: {
          950: '#05050A',
          900: '#0A0A16',
          800: '#14142B',
          700: '#1F1F41',
          400: '#7E7EE0',
          300: '#A5A5EC',
          100: '#E6E6FA',
        }
      },
      backgroundImage: {
        'space': "url('/lunar-bg.jpg')",
        'gradient-radial': 'radial-gradient(var(--tw-gradient-stops))',
      },
      animation: {
        'pulse-slow': 'pulse 4s cubic-bezier(0.4, 0, 0.6, 1) infinite',
        'float': 'float 6s ease-in-out infinite',
      },
      keyframes: {
        float: {
          '0%, 100%': { transform: 'translateY(0)' },
          '50%': { transform: 'translateY(-10px)' },
        }
      }
    },
  },
  plugins: [
    require('@tailwindcss/typography'),
  ],
}
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.timing_pkg.all;

entity counter_vhdl is
    port (
        clk   : in  std_logic;
        rst   : in  std_logic;
        q     : out std_logic_vector(COUNTER_WIDTH - 1 downto 0);
        pulse : out std_logic
    );
end entity counter_vhdl;

architecture rtl of counter_vhdl is
    signal cnt : unsigned(COUNTER_WIDTH - 1 downto 0) := (others => '0');
begin
    process (clk)
    begin
        if rising_edge(clk) then
            if rst = '1' then
                cnt   <= (others => '0');
                pulse <= '0';
            elsif cnt = PULSE_LIMIT then
                cnt   <= (others => '0');
                pulse <= '1';
            else
                cnt   <= cnt + 1;
                pulse <= '0';
            end if;
        end if;
    end process;

    q <= std_logic_vector(cnt);
end architecture rtl;

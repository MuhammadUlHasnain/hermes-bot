code to initialize bybit demo object

def _initialize_exchange(self):

        # setting = User.objects.filter(user=self.user).first()
        try:
            self.exchange = ccxt.bybit({
                "apiKey": self.user.API,
                "secret": self.user.SECRET,
                "enableRateLimit": True,
                "options": {
                    "defaultType": "linear",
                    "trade.type": "linear", # for USDT perpetual futures

                }
            })
            if self.user.Demo:
                self.exchange.enable_demo_trading(True)

            print("Bybit exchange initialized")
            logger.info("Bybit exchange initialized")
            return self.exchange
        except Exception as e:
            print('Bybit Exchange initialized failed', e)
            logger.info('Bybit Exchange initialized failed', e)


sample code to create order

def create_order(self, order_type, side, quantity, price):
        try:
            # data = self.exchange.create_order(self.symbol, order_type, side, quantity, price, params={'category': 'linear'})
            # converted normal create_order function to create_order_with_cost
            if self.pair_config['Amount_Type'] == "dollar":
                if order_type == 'market':
                    data = self.exchange.create_market_order_with_cost(self.symbol, side, quantity, params={'category': 'linear'})
                elif order_type == 'limit':
                    data = self.exchange.create_order(self.symbol, order_type, side, quantity, price, params={'category': 'linear'})
            else:
                data = self.exchange.create_order(self.symbol, order_type, side, quantity, price, params={'category': 'linear'})
            print(f'Order type: {order_type} - Side: {side} - Quantity: {quantity} - Price: {price}')
            logger.info(f'Order type: {order_type} - Side: {side} - Quantity: {quantity} - Price: {price}')
            return data
        except Exception as e:
            print(f"cannot create order {e}")
            logger.info(f"cannot create order {e}")


sample code to close open orders

def close_open_order(self, description):
        try:
            # position = self.exchange.fetch_position(symbol=self.symbol, params={'category': 'linear'})
            closing_symbol = self.symbol.replace('/', '')
            position = self.exchange.fetch_positions(symbols=closing_symbol, params={'category': 'linear'})
            # logger.info(position)
            size = float(position[0]['contracts'])
            self.Unrealized_Pnl = float((position[0]['unrealizedPnl']))

            side = position[0]['side']
            if self.pair_config['SLTP_Type'] == 'percentage':
                self.Percentage = self.Unrealized_Pnl / size * 1000
                self.last_trade_pnl = self.Unrealized_Pnl

            message = f"User: {self.user.username}\nBybit \nPair: {self.symbol} {datetime.now(pytz.timezone('Asia/Karachi'))}\n Closing Position\n {position}"
            channel_message = f"""Timezone: GMT+5 \n Time: {datetime.now(pytz.timezone('Asia/Karachi'))} \nExchange: Bybit \nSymbol: {self.symbol} \nClosing Position: {position} """
            self.SendTelegramMessage(message)
            self.SendTelegramChannelMessage(channel_message)
            if side == 'short':
                try:
                    detail = self.exchange.create_order(symbol=closing_symbol, type='market', amount=size, side='buy',params={'reduceOnly': True})
                    self.save_order(side, description, detail)
                    return detail
                except Exception as e:
                    print('Creating Order Failed at line 509', e)
                    logger.info('Creating Order Failed at line 509', e)

                print('====Bybit Short Order Closed ==== \n')
                logger.info('====Bybit Short Order Closed ==== \n')

            elif side == 'long':
                try:
                    detail = self.exchange.create_order(symbol=closing_symbol, type='market', amount=size, side='sell',params={'reduceOnly': True})
                    self.save_order(side, description, detail)
                    return detail
                except Exception as e:
                    print('Creating Order Failed at line 519', e)
                    logger.info('Creating Order Failed at line 519', e)

                print('====Bybit Long Order Closed ==== \n')
                logger.info('====Bybit Long Order Closed ==== \n')

        except Exception as e:
            print("No position found", e)
            logger.info("No position found", e)
            return None


sample code to close limit orders

def close_all_orders(self, description):
        logger.info(f"cancelling all limit orders of self.symbol: {self.symbol}, pair_config['pair_symbol']: {self.pair_config['pair_symbol']}")
        closing_symbol = self.symbol.replace('/', '')
        self.reset_trading_state()
        self.exchange.cancel_all_orders(symbol=closing_symbol)
        position = self.close_open_order(description)
        self.reason = description
        print(f'All BYBIT Orders Closed: {description}')
        logger.info(f'All BYBIT Orders Closed: {description}')
        return position



to get current open orders
            open_orders = self.exchange.fetch_open_orders(symbol=self.symbol, params={'category': 'linear'})

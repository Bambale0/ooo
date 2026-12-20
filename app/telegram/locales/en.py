"""Telegram cabinet copy for en."""

STRINGS = {'account.deleted': 'Your account was deleted. Access and API keys are disabled. Use /start to register '
                    'again.',
 'action.canceled': 'Confirmation canceled. Open the action again.',
 'action.done': 'Done.',
 'action.replayed': 'This action is already complete. No new transaction was created.',
 'balance.auto': 'Funds are credited in rubles after payment is confirmed.\n\n',
 'balance.available': 'Available balance: {0:.2f} ₽\n\n',
 'balance.cash': 'Balance: {0:.2f} ₽\n',
 'balance.credit_and_floor': 'Credit limit: {0:.2f} ₽\nNew request threshold: −{0:.2f} ₽\n',
 'balance.credit_multi': 'Credit limit: {0:.2f} ₽\nNew request threshold: −{1:.2f} ₽\n',
 'balance.crypto': 'Crypto Pay in USDT or TON',
 'balance.email': 'Receipt email: {0}\n\n',
 'balance.history': 'My invoices contains payment links and statuses. ',
 'balance.invoice': 'After confirmation we’ll create an invoice: {0}. ',
 'balance.minimum': 'To add funds, choose “Top up” and enter at least 1,000 ₽. ',
 'balance.multi': 'Balance: {0:.2f} ₽\n{1}Available balance: {2:.2f} ₽\n\n{3}Available methods: ',
 'balance.multi_confirm': '. We’ll show what you’ll pay and what your balance will receive before '
                          'creating the invoice. Credit is automatic after payment is confirmed.',
 'balance.refresh': 'If you’ve already paid, open the invoice and choose “Refresh”.',
 'balance.sbp': 'SBP bank transfer',
 'balance.surcharge': 'The payment amount includes a {0:g}% surcharge; your balance receives the amount '
                      'you entered. ',
 'balance.surcharge_exempt': 'No surcharge applies to your account. ',
 'button.agent': '🤖 AI integration guide (RU)',
 'button.back': '← Back',
 'button.balance': 'Balance',
 'button.cabinet': 'Open account',
 'button.cancel_invoice': 'Cancel invoice',
 'button.change_email': 'Change email',
 'button.close_ticket': 'Close ticket',
 'button.confirm': 'Confirm',
 'button.consent': 'I accept both documents',
 'button.create_key': 'Create key',
 'button.delete': 'Delete account',
 'button.development': 'Order a custom bot',
 'button.development_icon': '🤖 Order a custom bot',
 'button.docs': 'Documentation',
 'button.docs_icon': '📚 API documentation',
 'button.history': 'History',
 'button.invoices': 'My invoices',
 'button.keys': 'API keys',
 'button.legal': '📄 Legal documents',
 'button.more': 'More',
 'button.my_requests': '🤖 My development requests',
 'button.new_ticket': 'New ticket',
 'button.next': 'Next →',
 'button.open_referral': 'Open referral link',
 'button.open_web_docs': 'Open web documentation',
 'button.pay': 'Pay',
 'button.payment_method': 'Choose payment method',
 'button.pdf': '📄 Manual integration · PDF (RU)',
 'button.previous': '← Previous',
 'button.privacy': 'Privacy Policy',
 'button.referrals': 'Referral program',
 'button.refresh': 'Refresh',
 'button.revoke': 'Revoke',
 'button.select_model': 'Choose model',
 'button.settings': '👤 Account settings',
 'button.skip': 'Skip questionnaire',
 'button.support': 'Support',
 'button.terms': 'Terms of Use',
 'button.terms_short': 'Terms',
 'button.topup': 'Top up',
 'button.uuid': 'Find by UUID',
 'docs.agent_caption': 'AI agent guide (Russian). Copy the file contents into your agent.',
 'docs.delivery_failed': 'Couldn’t prepare or send the document. Please try again.',
 'docs.home': 'Neuronych API guide\n'
              '\n'
              'Start with authentication and request examples, then choose a model. You’ll need an API '
              'key from your account.\n'
              '\n',
 'docs.model_empty': 'No models are available.',
 'docs.model_list': 'Model documentation · {0}/{1}\n'
                    '\n'
                    'Choose a model to download a PDF or AI agent guide.',
 'docs.model_removed': 'This model is no longer available. Open the current model list.',
 'docs.model_selected': '{0}\nModel ID: {1}\n\nChoose how to integrate this model.',
 'docs.pdf_caption': '{0} — API documentation (Russian)',
 'error.action': 'Couldn’t complete the action. Open /start and check the result before retrying.',
 'error.input': 'We couldn’t read the input. Check the format and try again.',
 'error.payment': 'The payment service is temporarily unavailable. Check again later.',
 'error.unavailable': 'This action is unavailable. Check your input or return to the menu.',
 'history.charge': 'Charged: {0:.2f} ₽',
 'history.charge_pending': 'No confirmed charge yet.',
 'history.empty': 'No transactions yet. Your first top-up or generation will appear here.',
 'history.generation': 'Generation {0}\n{1}\n{2}{3}',
 'history.not_found': 'This transaction was not found in your account.',
 'history.payment': 'Payment {0}\n{1}\n{2:.2f} ₽',
 'history.search': 'Find a transaction\n'
                   '\n'
                   'Send the generation or payment UUID in one message. You can copy it from the API '
                   'response or invoice. We’ll show the status and amount for your account.',
 'history.transaction_id': 'Transaction UUID: {0}',
 'history.view': 'Transaction history\n'
                 '\n'
                 'See confirmed top-ups, charges, and refunds. Choose “Find by UUID” to check a '
                 'generation or an invoice.\n'
                 '\n',
 'home.welcome': 'Welcome to Neuronych! <tg-emoji emoji-id="5472055112702629499">👋</tg-emoji>\n'
                 'Balance: {0:.2f} ₽\n'
                 '\n'
                 'What would you like to do?\n'
                 '<tg-emoji emoji-id="5375464961822695044">🎬</tg-emoji> Try video generation for free.\n'
                 '<tg-emoji emoji-id="5372981976804366741">🤖</tg-emoji> Order a bot for automation or '
                 'AI.\n'
                 '\n'
                 'Use the buttons below to explore. /start opens the main menu.',
 'invoice.canceled': 'Invoice canceled.',
 'invoice.check': 'Check payment',
 'invoice.ready': 'Invoice {0}\n{1:.2f} ₽\n{2}',
 'key.active': 'Your active API keys',
 'key.confirm_create': 'Create API key “{0}”?',
 'key.empty': 'No active API keys yet.',
 'key.help': '\n'
             '\n'
             'Create one key per app so access is easy to manage. Open a key to configure generation '
             'notifications or revoke it. New keys are shown in full only once; store them securely.',
 'key.name': 'What should we call the new API key?\n'
             '\n'
             'Enter a name between 2 and 120 characters, for example “Website production”. This makes it '
             'easier to tell apps apart. You’ll confirm before the key is created.',
 'key.revoke': 'Revoke “{0}”? Apps using this API key will lose access.',
 'key.webhook': 'Set up notifications for your app.\n'
                '\n'
                'Send a public HTTPS URL that accepts POST requests with generation updates. We’ll '
                'generate a signing secret and show it after saving. See the API documentation for the '
                'notification format.\n'
                '\n'
                'To turn notifications off, type “off”. Use /cancel to go back.',
 'key.webhook_off': 'Webhook disabled.',
 'key.webhook_ready': 'Webhook configured. Save the signing secret:\n{0}',
 'keys.created': 'API key created. Save it now; it won’t be shown again.\n'
                 '\n'
                 '{0}\n'
                 '\n'
                 'Keep this key private.',
 'keys.revoked': 'The API key is revoked. Requests using it are no longer accepted.',
 'legal.review': 'Your legal documents\n'
                 '\n'
                 'Review the Terms of Use and Privacy Policy. Current version: {0}.\n'
                 '\n'
                 'Open both documents below. If you agree to this version, choose “I accept both '
                 'documents” to save your consent.',
 'legal.saved': 'Your consent to the current documents has been saved.',
 'menu.more': '⚙️ More\n\nDocuments, your requests, and account settings.',
 'method.crypto_pay': 'Crypto Bot · USDT / TON',
 'method.lava_card': 'Russian cards · Visa / Mastercard / Mir',
 'method.lava_paypal': 'PayPal · international cards (USD)',
 'method.lava_top': 'SBP · Lava.top',
 'method.lava_visa': 'International cards · Visa / Mastercard (USD)',
 'onboarding.company': 'Thanks! The questionnaire is optional.\n'
                       '\n'
                       'Step 1 of 2: company name.\n'
                       'Send it in one message, 2–255 characters. For example: “North Studio”.\n'
                       '\n'
                       'Choose “Skip questionnaire” to continue without it.',
 'onboarding.docs': 'Welcome to Neuronych! 👋\n'
                    '\n'
                    'Connect AI models to your project, manage API keys, top up your balance, and '
                    'contact support.\n'
                    '\n'
                    'Before registering, read the Terms of Use and Privacy Policy. Document version: '
                    '{0}.\n'
                    '\n'
                    'Choose “I accept both documents” only if you agree. You can then fill in the short '
                    'questionnaire or skip it.',
 'onboarding.existing': 'Your existing account was not changed and no new key was issued. An '
                        'administrator will check access.',
 'onboarding.limit': 'Your application is saved. Automatic registration is temporarily at capacity. An '
                     'administrator has been notified. Try /start later; there’s no need to reapply.',
 'onboarding.project': 'Company name saved.\n'
                       '\n'
                       'Step 2 of 2: your project.\n'
                       'Describe your project in a single message or choose “Skip questionnaire” to '
                       'continue.',
 'onboarding.ready': 'Your account is ready.\n'
                     '\n'
                     'Save this API key now; it won’t be shown again.\n'
                     '\n'
                     '{0}\n'
                     '\n'
                     'Keep it private. All account features are now available.',
 'onboarding.recovered': 'Your earlier application has been approved automatically.\n'
                         '\n'
                         'Save this API key now; it won’t be shown again.\n'
                         '\n'
                         '{0}\n'
                         '\n'
                         'Keep it private.',
 'onboarding.wait': 'Welcome to Neuronych!\n'
                    '\n'
                    'We’re preparing the partner documents. Registration will open when the Terms and '
                    'Privacy Policy are available. Try /start again later.',
 'onboarding.waiting': 'Your application is saved. Activation is temporarily unavailable and an '
                       'administrator has been notified. Try /start later; there’s no need to reapply.',
 'payment.cancel_confirm': 'Cancel the invoice for {0:.2f} ₽?',
 'payment.choose_method': 'Choose a way to top up. You’ll enter the amount next.',
 'payment.details': 'Invoice {0}\n'
                    'Top-up amount: {1:.2f} ₽\n'
                    'Amount due: {2}\n'
                    'Status: {3}\n'
                    '\n'
                    'Choose “Refresh” to check the status. If the invoice is still payable, a payment '
                    'button for {4} will appear below. Include this invoice number when contacting '
                    'support.',
 'payment.empty': 'No invoices yet.\n'
                  '\n'
                  'Return to Balance and choose “Top up”. You’ll review the amount before an invoice is '
                  'created.',
 'payment.fx_estimate': '≈ ${0:,.2f} USD (official rate; exact amount confirmed after invoice creation)',
 'payment.invoice.confirm': 'Payment method: {0}\n'
                            'Create an invoice for {1}?\n'
                            'Your balance will receive {2:,} ₽.',
 'payment.invoice.credited': 'Your balance will be credited automatically after payment is confirmed.',
 'payment.invoice.summary': 'Invoice {0}\n'
                            'Method: {1}\n'
                            'Top-up amount: {2:.2f} ₽\n'
                            'Amount due: {3}\n'
                            'Status: {4}\n'
                            '\n'
                            '{5}',
 'payment.invoice.unknown': 'Invoice creation hasn’t been confirmed and there is no payment link. This '
                            'invoice won’t be created again automatically; it needs to be checked. For a '
                            'new top-up you can choose a different payment method.',
 'payment.list': 'My invoices\n'
                 '\n'
                 'Choose an invoice to open the payment link, check its status, or cancel it. The newest '
                 'invoices are shown first.',
 'payment.method.amount': 'Payment method: {0}\n'
                          '\n'
                          '{1}How much would you like to add? Enter a whole amount of at least 1,000 ₽, '
                          'for example 3000.',
 'payment.method.email': 'Enter an email for your receipt and payment. You’ll choose an amount next.',
 'payment.method.email_balance': 'Receipt email: {0}\n\n',
 'payment.method.receipt_line': 'Receipt email: {0}.\n',
 'payment.method.receipt_tail': '\nReceipt email: {0}',
 'payment.replayed': 'This action is already complete. No new transaction was created.',
 'referral.code': '\n\nYour code: {0}. A shareable link is temporarily unavailable.',
 'referral.home': '🤝 Neuronych referral program\n'
                  '\n'
                  '• {0} of the full price of a paid development order.\n'
                  '• {1} of every API top-up by a referred customer, for life.\n'
                  '\n'
                  'Invited: {2}\n'
                  'Earned: {3:.2f} ₽\n'
                  '\n'
                  'Referrals are attributed on their first visit and do not change.',
 'referral.link': '\n\nYour link:\n{0}',
 'settings.delete_confirm': 'Delete your account? Your keys will be disabled and the remaining {0:.2f} ₽ '
                            'is nonrefundable. Running jobs will finish and be charged. Required '
                            'transaction records will be retained.',
 'settings.home': 'Docs and account\n'
                  '\n'
                  'The API guide explains authentication, requests, and how to retrieve results. For '
                  'help with integration, open Support in the main menu.\n'
                  '\n'
                  'Deleting your account is a separate action. Before confirming, you’ll see how this '
                  'affects keys, balance, and running jobs.',
 'status.0': 'Queued',
 'status.1': 'Submitting',
 'status.10': 'Paid',
 'status.11': 'Paid, awaiting credit',
 'status.12': 'Credited',
 'status.13': 'Expired',
 'status.14': 'Refunded',
 'status.15': 'Partially refunded',
 'status.16': 'Open',
 'status.17': 'In progress',
 'status.18': 'Closed',
 'status.19': 'Checking',
 'status.2': 'Processing',
 'status.20': 'Charge',
 'status.21': 'Top-up',
 'status.22': 'Refund',
 'status.23': 'Balance adjustment',
 'status.24': 'Transaction',
 'status.3': 'Completed',
 'status.4': 'Failed',
 'status.5': 'Canceled',
 'status.6': 'Under review',
 'status.7': 'Awaiting payment',
 'status.8': 'Invoice being created',
 'status.9': 'Invoice creation under review',
 'studio.open': 'Open API Studio',
 'studio.opens': 'API Studio opens inside Telegram.',
 'studio.unavailable': 'API Studio is temporarily unavailable.',
 'support.add_reply': 'Send a message or file to reply.',
 'support.close': 'Close this ticket? You’ll need a new ticket for a future question.',
 'support.created': 'Ticket {0} created. Send a message, screenshot, or file (up to 20 MB each).',
 'support.empty': 'No support tickets yet.',
 'support.file': 'File: {0}',
 'support.list': 'Support tickets',
 'support.list_help': '\n'
                      '\n'
                      'We can help with setup, generation, and payments. Open an existing ticket or '
                      'create one. Include the generation or invoice ID and what you expected to happen. '
                      'Do not send API keys or secrets.',
 'support.newer': 'Newer messages',
 'support.older': 'Older messages',
 'support.reply_saved': 'Message added. You can send another message or file.',
 'support.subject': 'Briefly describe the issue in 2–200 characters. You can then send messages and '
                    'files up to 20 MB each.',
 'support.ticket': 'Ticket {0}\n{1}\n{2}',
 'support.you': 'You',
 'topup.amount': 'How much would you like to add?\n'
                 '\n'
                 'Enter a whole amount in rubles, at least 1,000 ₽, without spaces or a currency sign. '
                 'Example: 3000. You’ll review the amount before an invoice is created. Use /cancel to '
                 'go back.',
 'topup.ask_email': 'Enter an email for your receipt and payment. We’ll save it for your next top-up.\n'
                    '\n'
                    'You’ll enter the amount next. Use /cancel to go back.',
 'topup.change_email': 'Send a new email for receipts and payments. We’ll save it for future top-ups.\n'
                       '\n'
                       'Use /cancel to cancel the change.',
 'topup.confirm_legacy': 'Create an invoice for {0:,} ₽?',
 'topup.confirm_retained': 'Create an invoice for {0:,.0f} ₽?\nYour balance will receive {1:,} ₽',
 'topup.email_changed': 'Receipt email updated: {0}',
 'topup.email_saved': 'Email saved. How much would you like to add?\n'
                      '\n'
                      'Enter a whole amount in rubles, at least 1,000 ₽, without spaces or a currency '
                      'sign. Example: 3000.',
 'topup.saved_email': 'How much would you like to add?\n'
                      '\n'
                      'Receipt email: {0}.\n'
                      'Enter a whole amount in rubles, at least 1,000 ₽, without spaces or a currency '
                      'sign. Example: 3000.',
 'topup.surcharge': 'the payment amount includes a {0:g}% surcharge.',
 'topup.surcharge_exempt': 'no extra surcharge applies.',
 'trial.choose': 'Try video generation 🎬\n'
                 'Free runs left: {0} of 2.\n'
                 '\n'
                 'Choose a model below, describe your video, and confirm the request. It costs you 0 ₽. '
                 'All parameters of enabled video models are supported, including references in JSON.\n'
                 '\n'
                 'An accepted request uses one attempt even if generation later fails. Registering again '
                 'won’t restore attempts. Your result will arrive in this chat.',
 'trial.confirm': 'Run the free {0} test? It costs 0 ₽ and uses one of your two trial attempts.',
 'trial.prompt': 'You selected {0}.\n'
                 '\n'
                 'Describe the scene, style, lighting, and camera movement. You’ll be asked to confirm '
                 'before generation starts.\n'
                 '\n'
                 'For advanced settings or references, send the full videos/generations JSON as text or '
                 'a .json file up to 1 MB. Parameters will be kept and the model is already selected. '
                 'Return to the menu to choose a different model.',
 'trial.queued': 'Trial run {0} is queued. Cost: 0 ₽. We’ll send you the result.'}
